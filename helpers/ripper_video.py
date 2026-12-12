"""Video pipeline using V6's destination and Music ripper's SQLite catalog."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess


def settings(root,output_dir=None):
    from helpers.download_folder import default_download_folder
    root=Path(root).resolve()
    if not (root/'cli_ripper.py').is_file():raise ValueError('Music ripper was not found at its configured location.')
    config=json.loads((root/'config.json').read_text(encoding='utf-8')) if (root/'config.json').exists() else {}
    vault=Path(output_dir) if output_dir is not None else default_download_folder()
    ffmpeg=config.get('ffmpeg_path') or (str(root/'ffmpeg.exe') if (root/'ffmpeg.exe').exists() else shutil.which('ffmpeg'))
    if not ffmpeg or not Path(ffmpeg).is_file():raise ValueError('Music ripper needs FFmpeg to download videos.')
    return vault.resolve(),Path(ffmpeg).resolve()


def existing(root,video_id,output_dir=None):
    db=Path(root)/'nexus_v2.db'
    if not db.exists():return None
    conn=sqlite3.connect(db,timeout=10)
    try:
        tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in ('v6_video_downloads','local_vault'):
            if table not in tables:continue
            row=conn.execute(f'SELECT local_path FROM {table} WHERE video_id=? AND is_video=1',(video_id,)).fetchone()
            if row:
                path=Path(row[0]).resolve()
                if output_dir is not None and not path.is_relative_to(Path(output_dir).resolve()):continue
                if path.is_file() and path.stat().st_size>0:return str(path)
    finally:conn.close()
    return None


def register(root,video_id,title,path):
    conn=sqlite3.connect(Path(root)/'nexus_v2.db',timeout=15)
    try:
        with conn:
            schema='(video_id TEXT PRIMARY KEY,friendly_name TEXT,local_path TEXT,format_type TEXT,art_path TEXT,is_video INTEGER)'
            conn.execute('CREATE TABLE IF NOT EXISTS local_vault '+schema)
            conn.execute('CREATE TABLE IF NOT EXISTS v6_video_downloads '+schema)
            values=(video_id,title,str(path),'mp4','',1)
            conn.execute('INSERT OR REPLACE INTO v6_video_downloads VALUES (?,?,?,?,?,?)',values)
            # Keep a pre-existing audio entry visible in Music ripper.
            row=conn.execute('SELECT is_video FROM local_vault WHERE video_id=?',(video_id,)).fetchone()
            if row is None or row[0]:conn.execute('INSERT OR REPLACE INTO local_vault VALUES (?,?,?,?,?,?)',values)
    finally:conn.close()


def publish_download(path, vault):
    if path.parent == vault:
        return path
    final = vault / path.name
    if os.name == 'nt':
        path.rename(final)
    else:
        os.link(path, final)
        path.unlink()
    return final


def download(root,video_id,emit,ydl_factory=None,probe=None,output_dir=None,*,staging=None,checkpoint=lambda: None):
    from helpers.media_video_source import youtube_id
    if youtube_id('https://youtu.be/'+video_id)!=video_id:raise ValueError('Invalid YouTube video ID.')
    vault,ffmpeg=settings(root,output_dir)
    checkpoint()
    found=existing(root,video_id,vault)
    if found:return {'path':found,'existing':True}
    vault.mkdir(parents=True,exist_ok=True)
    ffprobe=ffmpeg.with_name('ffprobe'+ffmpeg.suffix)
    ffprobe=str(ffprobe) if ffprobe.exists() else shutil.which('ffprobe')
    if not ffprobe:raise ValueError('FFprobe is needed to verify the downloaded video.')
    def progress(event):
        checkpoint()
        if event.get('status')=='downloading':
            total=event.get('total_bytes') or event.get('total_bytes_estimate') or 0
            emit({'state':'downloading','percent':min(99,int(event.get('downloaded_bytes',0)*100/total)) if total else None})
        elif event.get('status')=='finished':emit({'state':'processing','percent':None})
    class QuietLogger:
        def debug(self,*args):pass
        def warning(self,*args):pass
        def error(self,*args):pass
    output = staging or vault
    options={'outtmpl':str(output/'%(title).150B [%(id)s].%(ext)s'),'quiet':True,'no_warnings':True,
             'logger':QuietLogger(),'windowsfilenames':True,'noplaylist':True,'overwrites':False,
             'format':'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]',
             'merge_output_format':'mp4','ffmpeg_location':str(ffmpeg),'progress_hooks':[progress],
             'postprocessor_hooks':[lambda event: checkpoint()],
             'socket_timeout':20,'retries':3,'fragment_retries':3}
    if ydl_factory is None:
        import yt_dlp
        ydl_factory=yt_dlp.YoutubeDL
    with ydl_factory(options) as ydl:
        info=ydl.extract_info('https://www.youtube.com/watch?v='+video_id,download=True)
        if not info or info.get('id')!=video_id:raise ValueError('The downloader returned a different video.')
        # yt-dlp's final postprocessed path; never guess the newest file in the vault.
        path=Path(info.get('filepath') or ydl.prepare_filename(info)).resolve()
    checkpoint()
    if not path.is_relative_to(output) or path.suffix.lower()!='.mp4' or not path.is_file() or path.stat().st_size==0:
        raise ValueError('The expected MP4 file was not found in the selected download folder.')
    runner=probe or subprocess.run
    result=runner([ffprobe,'-v','error','-select_streams','v:0','-show_entries','stream=codec_type','-of','json',str(path)],
                  capture_output=True,text=True,timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode or not any(s.get('codec_type')=='video' for s in json.loads(result.stdout).get('streams',[])):
        raise ValueError('The downloaded file could not be verified as video.')
    checkpoint()
    path = publish_download(path, vault) if staging else path
    register(root,video_id,str(info.get('title') or video_id),path)
    return {'path':str(path),'existing':False}
