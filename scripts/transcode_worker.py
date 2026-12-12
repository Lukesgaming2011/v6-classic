"""Detached worker; never hold a chat request open while encoding."""
import argparse
from pathlib import Path
import json
import os
import re
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from helpers.transcode_jobs import Queue, executable, probe


class Cancelled(Exception): pass


def verify(path, source_duration, needs_video=True):
    data, duration = probe(path)
    kind = 'video' if needs_video else 'audio'
    if not any(s.get('codec_type') == kind for s in data['streams']): raise ValueError(f'Output has no {kind} stream.')
    if abs(duration - source_duration) > max(2, source_duration * .02): raise ValueError('Output duration does not match the source.')
    if Path(path).stat().st_size == 0: raise ValueError('Output is empty.')


def run(queue, key):
    import psutil
    queue.save(key, pid=os.getpid(), process_created=psutil.Process().create_time())
    while not queue.claim(key):
        if queue.cancelled(key): queue.save(key, state='cancelled', phase='Cancelled'); return
        queue.save(key, state='queued', phase='Waiting for the previous job')
        time.sleep(1)
    payload = queue.get(key)['payload']; stop = threading.Event(); process = None; partial = None
    def monitor():
        while not stop.wait(.5):
            queue.save(key)  # heartbeat also during scanning or quiet encoders
            if queue.cancelled(key) and process is not None and process.poll() is None:
                process.terminate()
                try: process.wait(timeout=5)
                except subprocess.TimeoutExpired: process.kill()
    watcher = threading.Thread(target=monitor, daemon=True); watcher.start()
    try:
        for index, item in enumerate(payload['items']):
            if queue.cancelled(key): raise Cancelled()
            src, dst = Path(item['input']), Path(item['output'])
            if src.resolve() == dst.resolve(): raise ValueError('Source and output must be different files.')
            for other in psutil.process_iter(['pid','name','cmdline']):
                try:
                    if (other.info['name'] or '').lower() not in ('handbrakecli.exe','ffmpeg.exe','handbrakecli','ffmpeg'):continue
                    paths=other.info['cmdline'] or []
                    if any(os.path.normcase(arg)==os.path.normcase(str(src)) for arg in paths):
                        raise ValueError('Another encoder is already processing this source. Wait for it to finish before retrying.')
                except (psutil.NoSuchProcess,psutil.AccessDenied):pass
            queue.save(key, current=src.name, output=str(dst), completed=index, phase='Inspecting source', item_percent=None, eta_seconds=None, fps=None)
            _, duration = probe(src)
            video = payload.get('format', 'mp4') not in ('mp3', 'wav', 'flac', 'ogg', 'm4a', 'aac')
            if dst.exists():
                verify(dst, duration, video)
                queue.save(key, completed=index + 1, percent=100 * (index + 1) / len(payload['items']), phase='Verified existing output')
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            partial = dst.with_name(f'.{dst.stem}.v6-{key}.partial{dst.suffix}')
            if payload['engine'] == 'handbrake':
                command = [executable('HandBrakeCLI'), '--json']
                if payload.get('preset_data'):
                    preset = queue.root / f'{key}.preset.json'; preset.write_text(json.dumps(payload['preset_data']), encoding='utf-8')
                    command += ['--preset-import-file', str(preset)]
                command += ['-Z', payload['preset'], '-i', str(src), '-o', str(partial)]
                if payload.get('rf') is not None: command += ['-q', str(float(payload['rf']))]
            else:
                from helpers.transcode_convert import ffmpeg_command
                command = ffmpeg_command(payload, src, partial)
            queue.save(key, state='running', phase='Transcoding')
            with (queue.root / f'{key}.encoder.log').open('ab') as log:
                process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=log, stdin=subprocess.DEVNULL,
                                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                buffer = ''; last = 0
                for raw in iter(process.stdout.readline, b''):
                    line = raw.decode('utf-8', errors='replace'); log.write(raw)
                    fraction = eta = fps = None
                    if payload['engine'] == 'handbrake':
                        if line.lstrip().startswith('Progress:'): buffer = line.split('Progress:', 1)[1].strip()
                        elif buffer: buffer += line
                        if buffer:
                            try:
                                obj, _ = json.JSONDecoder().raw_decode(buffer); buffer = ''
                                work = obj.get('Working', {}); fraction = work.get('Progress'); eta = work.get('ETASeconds'); fps = work.get('Rate')
                            except json.JSONDecodeError:
                                if len(buffer) > 100000: buffer = ''
                        match = re.search(r'Encoding:.*?([\d.]+)\s*%', line)
                        if fraction is None and match: fraction = float(match[1]) / 100
                    elif line.startswith('out_time_us='):
                        try: fraction = float(line.split('=', 1)[1]) / 1000000 / duration
                        except ValueError: pass
                    if fraction is not None and time.monotonic() - last > .25:
                        fraction = max(0, min(.999, float(fraction))); last = time.monotonic()
                        queue.save(key, item_percent=round(fraction * 100, 1), percent=round((index + fraction) / len(payload['items']) * 100, 1), eta_seconds=eta, fps=fps)
                code = process.wait()
                process.stdout.close()
            if queue.cancelled(key): raise Cancelled()
            if code:
                tail = (queue.root / f'{key}.encoder.log').read_bytes()[-2000:].decode('utf-8', errors='replace')
                raise ValueError(f'Encoder exited with code {code}. {tail}')
            queue.save(key, state='verifying', phase='Verifying output', item_percent=100)
            verify(partial, duration, video)
            if queue.cancelled(key): raise Cancelled()
            # Atomic publication without overwriting a destination created during encoding.
            if os.name == 'nt': os.rename(partial, dst)
            else: os.link(partial, dst); partial.unlink()
            partial = None
            queue.save(key, state='running', completed=index + 1, percent=100 * (index + 1) / len(payload['items']))
        queue.save(key, state='completed', phase='Outputs verified', percent=100, item_percent=100, eta_seconds=None)
    except Cancelled:
        try:
            if partial is not None:
                partial.unlink(missing_ok=True)
                partial = None
        except OSError as exc:
            queue.save(key, state='failed', phase='Cleanup failed', error=str(exc))
        else:
            queue.save(key, state='cancelled', phase='Cancelled')
    except Exception as exc:
        queue.save(key, state='failed', phase='Encoding failed', error=str(exc)[-2400:])
    finally:
        stop.set(); watcher.join(timeout=6)
        if process is not None and process.poll() is None: process.terminate(); process.wait(timeout=10)
        if partial is not None: partial.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--root', required=True); parser.add_argument('--job', required=True)
    args = parser.parse_args(); run(Queue(args.root), args.job)
