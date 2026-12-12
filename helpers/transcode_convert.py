"""FFmpeg conversion plans for the shared background queue."""
from pathlib import Path
import json
from helpers.transcode_jobs import Queue, executable, probe

FORMATS = {'mp4', 'mkv', 'mov', 'avi', 'webm', 'mp3', 'wav', 'flac', 'ogg', 'm4a', 'aac'}
AUDIO = {'mp3': 'libmp3lame', 'wav': 'pcm_s16le', 'flac': 'flac', 'ogg': 'libvorbis', 'm4a': 'aac', 'aac': 'aac'}


def conversion(args):
    src = Path(str(args.get('input_path', '')).strip('\"\''))
    fmt = str(args.get('output_format', 'mp4')).lower().lstrip('.')
    mode = str(args.get('mode', '2d')).lower()
    if not src.is_absolute() or not src.is_file(): raise ValueError('input_path must be an existing absolute file.')
    if fmt not in FORMATS: raise ValueError('Supported output formats: ' + ', '.join(sorted(FORMATS)))
    if mode not in ('2d', 'sbs', 'tab', 'anaglyph'): raise ValueError('Use 2d, sbs, tab, or anaglyph mode.')
    suffix = '' if mode == '2d' else '_' + mode
    dst = Path(args['output_path']) if args.get('output_path') else src.with_name(src.stem + suffix + '.' + fmt)
    if not dst.is_absolute() or dst.suffix.lower() != '.' + fmt: raise ValueError('output_path must be absolute with the selected format extension.')
    if dst.resolve() == src.resolve(): raise ValueError('Choose a different output file; sources are never overwritten.')
    return dict(engine='ffmpeg', format=fmt, mode=mode, items=[dict(input=str(src), output=str(dst))])


def ffmpeg_command(payload, src, dst):
    fmt, mode = payload['format'], payload.get('mode', '2d')
    streams = probe(src)[0]['streams']; videos = [s for s in streams if s['codec_type'] == 'video']
    cmd = [executable('ffmpeg'), '-hide_banner', '-nostdin', '-n', '-i', str(src)]
    if fmt in AUDIO:
        cmd += ['-map', '0:a:0', '-vn', '-c:a', AUDIO[fmt]]
    else:
        if mode != '2d':
            if len(videos) < 2: raise ValueError('Stereo conversion requires separate left and right video streams.')
            graph = {'sbs': 'hstack=inputs=2', 'tab': 'vstack=inputs=2',
                     'anaglyph': 'hstack=inputs=2,stereo3d=sbsl:arcd'}[mode]
            cmd += ['-filter_complex', f'[0:v:0][0:v:1]{graph}[v]', '-map', '[v]']
        else: cmd += ['-map', '0:v:0']
        cmd += ['-map', '0:a?', '-c:v', 'libvpx-vp9' if fmt == 'webm' else 'libx264',
                '-c:a', 'libopus' if fmt == 'webm' else 'aac']
        if fmt != 'webm': cmd += ['-crf', '20', '-preset', 'medium', '-pix_fmt', 'yuv420p']
        if fmt in ('mp4', 'mov'): cmd += ['-movflags', '+faststart']
    return cmd + ['-progress', 'pipe:1', '-nostats', str(dst)]


def tool(args):
    try:
        q = Queue(); action = args.get('action', 'start')
        if action in ('status', 'list'): return json.dumps({'jobs': [{k:v for k,v in job.items() if k not in ('payload','pid','process_created')} for job in q.list()]})
        if action == 'cancel': return json.dumps(q.cancel(args.get('job_id', '')))
        payload = conversion(args)
        if action == 'plan' or str(args.get('commit', True)).lower() == 'false': return json.dumps({'state': 'planned', **payload})
        if action != 'start': raise ValueError('Use start, plan, status, list, or cancel.')
        job = q.start(payload)
        return json.dumps({'id': job['id'], 'state': job['state'], 'message': 'Conversion queued in the background. Follow progress in the media bar; not finished yet.'})
    except Exception as exc: return f'Error: {exc}'
