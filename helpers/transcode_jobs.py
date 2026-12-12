"""Persistent, detached media jobs. Completion means a probed, published output."""
from pathlib import Path
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid
import threading
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
ACTIVE = ('queued', 'running', 'verifying')
VIDEO = {'.mkv', '.mp4', '.mov', '.avi', '.m4v', '.webm', '.ts', '.m2ts'}


def executable(name):
    found = shutil.which(name)
    if not found and name == 'HandBrakeCLI':
        candidate = Path.home() / 'Downloads/HandBrakeCLI_Extracted/HandBrakeCLI.exe'
        if candidate.is_file(): found = str(candidate)
    if not found: raise ValueError(f'{name} is not installed or available on PATH.')
    return found


def preset_name(value):
    key = re.sub(r'[-\s]', '', str(value or 'DVD')).lower()
    return {'dvd': 'DVD', 'bluray': 'Blue-ray', 'basicbluray': 'Blue-ray basic',
            'bluraybasic': 'Blue-ray basic', 'blueray': 'Blue-ray', 'basicblueray': 'Blue-ray basic',
            'blueraybasic': 'Blue-ray basic'}.get(key, str(value))


def safe_name(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(value)).strip(' .')
    if not value or value in ('.', '..'): raise ValueError('A valid output name is required.')
    return value


def plan(args, kind='movie'):
    """Read source files only; choose one main feature per movie folder by size."""
    src = Path(str(args.get('src_dir', '')).strip('\"\'' )).expanduser()
    dst = Path(str(args.get('dst_root', Path.home() / 'Videos')).strip('\"\'' )).expanduser()
    if not src.is_absolute() or not src.is_dir(): raise ValueError('src_dir must be an existing absolute folder.')
    if not dst.is_absolute(): raise ValueError('dst_root must be an absolute folder.')
    jobs = []
    def videos(folder):
        return sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO), key=lambda p: p.name.lower())
    if kind == 'tv':
        season = int(args.get('season', 0))
        if season < 1 or not args.get('show_name'): raise ValueError('show_name and a positive season are required.')
        target = dst / safe_name(args['show_name'])
        if str(args.get('season_folder', True)).lower() != 'false': target /= f'Season {season:02}'
        for i, file in enumerate(videos(src), 1): jobs.append({'input': str(file), 'output': str(target / f'S{season:02}E{i:02}.mp4')})
    else:
        folders = [src] + sorted((p for p in src.iterdir() if p.is_dir()), key=lambda p: p.name.lower())
        for folder in folders:
            files = videos(folder)
            if not files: continue
            title = safe_name(args.get('clean_name') or folder.name)
            if args.get('year'): title += f" ({int(args['year'])})"
            extras = str(args.get('include_extras', False)).lower() == 'true'
            chosen = files if extras else [max(files, key=lambda p: p.stat().st_size)]
            for file in chosen:
                out = dst / title / ((safe_name(file.stem) if extras else title) + '.mp4')
                jobs.append({'input': str(file), 'output': str(out)})
    if not jobs: raise ValueError('No supported video files found in the source folder or its immediate movie folders.')
    outputs = [os.path.normcase(j['output']) for j in jobs]
    if len(set(outputs)) != len(outputs): raise ValueError('The requested names produce duplicate output paths.')
    return {'engine': 'handbrake', 'preset': preset_name(args.get('preset', 'DVD')), 'rf': args.get('rf'), 'items': jobs}


def probe(path):
    result = subprocess.run([executable('ffprobe'), '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(path)],
                            capture_output=True, text=True, timeout=45, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode: raise ValueError(f'Cannot inspect media: {Path(path).name}')
    data = json.loads(result.stdout)
    duration = float(data.get('format', {}).get('duration', 0))
    if duration <= 0: raise ValueError(f'Media has no measurable duration: {Path(path).name}')
    return data, duration


class Queue:
    def __init__(self, root=None):
        self.root = Path(root) if root else ROOT / 'data/media-jobs'
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'jobs.sqlite3'
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, created REAL, state TEXT, cancel INTEGER, heartbeat REAL, data TEXT)')

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db: yield db
        finally: db.close()

    def save(self, key, **changes):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM jobs WHERE id=?', (key,)).fetchone()
            data = json.loads(row['data']); data.update(changes)
            db.execute('UPDATE jobs SET state=?, heartbeat=?, data=? WHERE id=?',
                       (data['state'], time.time(), json.dumps(data), key))
        return data

    def list(self):
        with self.db() as db:
            rows = db.execute("""SELECT * FROM jobs WHERE state IN ('queued','running','verifying')
                OR id IN (SELECT id FROM jobs ORDER BY created DESC LIMIT 10)
                ORDER BY CASE WHEN state IN ('running','verifying') THEN 0 WHEN state='queued' THEN 1 ELSE 2 END,
                CASE WHEN state IN ('queued','running','verifying') THEN created END ASC, created DESC""").fetchall()
        result = []
        for row in rows:
            data = json.loads(row['data'])
            if row['state'] in ACTIVE and time.time() - row['heartbeat'] > 30:
                # Check the owning worker before calling a long job interrupted.
                import psutil
                try:
                    process = psutil.Process(data['pid'])
                    alive = abs(process.create_time() - data['process_created']) < 1 and process.is_running()
                except (psutil.Error, KeyError): alive = False
                if not alive:
                    data = self.save(row['id'], state='interrupted', phase='Interrupted', error='The encoding worker stopped. Start a new job to retry.')
            result.append(data)
        return result

    def get(self, key):
        with self.db() as db:
            row = db.execute('SELECT * FROM jobs WHERE id=?', (key,)).fetchone()
        if not row: raise ValueError('Transcode job not found.')
        return json.loads(row['data'])

    def cancelled(self, key):
        with self.db() as db: return bool(db.execute('SELECT cancel FROM jobs WHERE id=?', (key,)).fetchone()[0])

    def cancel(self, key):
        self.get(key)
        with self.db() as db: db.execute('UPDATE jobs SET cancel=1 WHERE id=? AND state IN (?,?,?)', (key, *ACTIVE))
        return self.get(key)

    def start(self, payload, launch=True):
        executable('ffprobe'); executable('HandBrakeCLI' if payload['engine'] == 'handbrake' else 'ffmpeg')
        if payload['engine'] == 'handbrake':
            payload = dict(payload, preset=preset_name(payload.get('preset', 'DVD')))
            # Validate custom presets before accepting the job. Built-ins are checked by HandBrake itself.
            custom = Path(os.environ.get('APPDATA', '')) / 'HandBrake/presets.json'
            if payload['preset'] in ('DVD', 'Blue-ray', 'Blue-ray basic'):
                if not custom.is_file(): raise ValueError(f"The custom preset {payload['preset']} is not installed.")
                content = json.loads(custom.read_text(encoding='utf-8-sig'))
                def find(nodes):
                    for node in nodes:
                        if node.get('PresetName') == payload['preset'] and not node.get('Folder'): return node
                        child = find(node.get('ChildrenArray', []))
                        if child: return child
                selected = find(content.get('PresetList', []))
                if not selected: raise ValueError(f"The custom preset {payload['preset']} was not found.")
                payload['preset_data'] = {**{k: v for k, v in content.items() if k != 'PresetList'}, 'PresetList': [selected]}
        # Duplicate start requests reuse the existing job; serialized against other callers.
        self.list()
        key = uuid.uuid4().hex
        data = dict(id=key, state='queued', phase='Queued', created=time.time(), percent=0, item_percent=None,
                    completed=0, total=len(payload['items']), current='', error='', payload=payload)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            for row in db.execute('SELECT data FROM jobs WHERE state IN (?,?,?)', ACTIVE):
                existing = json.loads(row[0])
                overlap = set(os.path.normcase(j['output']) for j in existing['payload']['items']) & set(os.path.normcase(j['output']) for j in payload['items'])
                if overlap:
                    if existing['payload'] == payload: return existing
                    raise ValueError('An active job already targets one of these output files.')
            db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?)', (key, data['created'], 'queued', 0, time.time(), json.dumps(data)))
        if launch:
            try:
                with (self.root / f'{key}.log').open('ab') as log:
                    process=subprocess.Popen([sys.executable, str(ROOT / 'scripts/transcode_worker.py'), '--root', str(self.root.resolve()), '--job', key],
                        stdin=subprocess.DEVNULL, stdout=log, stderr=log, close_fds=True,
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    threading.Thread(target=process.wait,daemon=True).start()
            except Exception as exc:
                self.save(key, state='failed', error=f'Could not start the encoding worker: {exc}')
                raise
            from helpers.task_runtime import follow_background_job

            def worker_state():
                exited = process.poll() is not None
                state = self.get(key)['state']
                if state in ACTIVE and exited:
                    state = self.save(key, state='interrupted', phase='Interrupted',
                                      error='The encoding worker stopped before reporting completion.')['state']
                return state

            follow_background_job('Transcode', worker_state, lambda: self.cancel(key), ACTIVE)
        return self.get(key)

    def claim(self, key):
        self.list()
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT 1 FROM jobs WHERE state IN ('running','verifying')").fetchone(): return False
            row = db.execute("SELECT id FROM jobs WHERE state='queued' ORDER BY created LIMIT 1").fetchone()
            if not row or row[0] != key: return False
            db.execute("UPDATE jobs SET state='running' WHERE id=?", (key,))
        self.save(key, state='running', phase='Inspecting source')
        return True


def tool(args, kind='movie'):
    try:
        queue = Queue(); action = args.get('action', 'start')
        if action in ('status', 'list'): return json.dumps({'jobs': [{k:v for k,v in job.items() if k not in ('payload','pid','process_created')} for job in queue.list()]}, ensure_ascii=False)
        if action == 'cancel': return json.dumps(queue.cancel(args.get('job_id', '')))
        payload = plan(args, kind)
        if action == 'plan' or str(args.get('commit', True)).lower() == 'false': return json.dumps({'state': 'planned', **payload})
        if action != 'start': raise ValueError('Use start, plan, status, list, or cancel.')
        job = queue.start(payload)
        return json.dumps({'id': job['id'], 'state': job['state'], 'files': job['total'], 'preset': payload['preset'],
                           'message': 'Queued in the background. Not finished yet. Progress and Stop are available in the media bar.'})
    except Exception as exc: return f'Error: {exc}'
