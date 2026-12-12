"""Verified MP3 matches using Music ripper's destination and additive catalog."""
import base64
import io
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
from contextlib import contextmanager
from helpers.ripper_video import settings


@contextmanager
def database(path,timeout=10):
    db=sqlite3.connect(path,timeout=timeout)
    try:
        with db:yield db
    finally:db.close()


def existing_audio(root,video_id,output_dir):
    catalog=Path(root)/'nexus_v2.db'
    if not catalog.exists():return None
    with database(catalog,timeout=10) as db:
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in ('v6_audio_downloads','local_vault'):
            if table not in tables:continue
            row=db.execute(f'SELECT local_path FROM {table} WHERE video_id=? AND is_video=0',(video_id,)).fetchone()
            if row:
                path=Path(row[0]).resolve()
                if path.suffix.lower()=='.mp3' and path.is_relative_to(Path(output_dir).resolve()) and path.is_file() and path.stat().st_size>0:return str(path)
    return None


def register(root,video_id,title,path):
    with database(Path(root)/'nexus_v2.db',timeout=15) as db:
        schema='(video_id TEXT PRIMARY KEY,friendly_name TEXT,local_path TEXT,format_type TEXT,art_path TEXT,is_video INTEGER)'
        db.execute('CREATE TABLE IF NOT EXISTS local_vault '+schema);db.execute('CREATE TABLE IF NOT EXISTS v6_audio_downloads '+schema)
        values=(video_id,title,str(path),'mp3','',0)
        db.execute('INSERT OR REPLACE INTO v6_audio_downloads VALUES(?,?,?,?,?,?)',values)
        old=db.execute('SELECT local_path FROM local_vault WHERE video_id=?',(video_id,)).fetchone()
        if old is None or Path(old[0]).resolve()==Path(path).resolve():db.execute('INSERT OR REPLACE INTO local_vault VALUES(?,?,?,?,?,?)',values)


def download(root,video_id,metadata,emit,output_dir=None,ydl_factory=None,probe=None,*,staging=None,checkpoint=lambda: None):
    from helpers.media_video_source import youtube_id
    from helpers.ripper_video import publish_download
    if youtube_id('https://youtu.be/'+video_id)!=video_id:raise ValueError('Invalid YouTube source ID.')
    vault,ffmpeg=settings(root,output_dir);vault.mkdir(parents=True,exist_ok=True)
    checkpoint()
    output = staging or vault
    ffprobe=ffmpeg.with_name('ffprobe'+ffmpeg.suffix)
    ffprobe=str(ffprobe) if ffprobe.exists() else shutil.which('ffprobe')
    if not ffprobe:raise ValueError('FFprobe is required to verify the MP3.')
    found=existing_audio(root,video_id,vault);path=Path(found) if found else None
    def progress(event):
        checkpoint()
        if event.get('status')=='downloading':
            total=event.get('total_bytes') or event.get('total_bytes_estimate')
            emit(dict(state='downloading',percent=min(99,int(event.get('downloaded_bytes',0)*100/total)) if total else None))
        elif event.get('status')=='finished':emit(dict(state='processing',percent=None))
    if not found:
        if ydl_factory is None:
            import yt_dlp
            ydl_factory=yt_dlp.YoutubeDL
        options=dict(quiet=True,no_warnings=True,windowsfilenames=True,noplaylist=True,overwrites=False,
            outtmpl=str(output/'%(title).120B [%(id)s]-audio.%(ext)s'),format='bestaudio/best',ffmpeg_location=str(ffmpeg),
            progress_hooks=[progress],socket_timeout=20,retries=3,
            postprocessor_hooks=[lambda event: checkpoint()],
            postprocessors=[{'key':'FFmpegExtractAudio','preferredcodec':'mp3','preferredquality':'192'}])
        with ydl_factory(options) as ydl:
            info=ydl.extract_info('https://www.youtube.com/watch?v='+video_id,download=True)
            if not info or info.get('id')!=video_id:raise ValueError('Downloader returned a different source.')
            path=Path(info.get('filepath') or ydl.prepare_filename(info)).with_suffix('.mp3').resolve()
    checkpoint()
    if not path or not path.resolve().is_relative_to(vault if found else output) or path.suffix.lower()!='.mp3' or not path.is_file():raise ValueError('The exact MP3 output was not found in the selected folder.')
    emit(dict(state='processing',percent=None))
    runner=probe or subprocess.run
    checked=runner([ffprobe,'-v','error','-show_entries','stream=codec_type:format=duration','-of','json',str(path)],capture_output=True,text=True,timeout=30,
                   creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    data=json.loads(checked.stdout) if checked.returncode==0 else {}
    duration=float(data.get('format',{}).get('duration') or 0);expected=float(metadata.get('duration') or 0)
    if not any(s.get('codec_type')=='audio' for s in data.get('streams',[])) or duration<=0 or expected and abs(duration-expected)>max(12,expected*.05):raise ValueError('MP3 audio/duration verification failed.')
    from mutagen.id3 import ID3,TIT2,TPE1,TALB,APIC,WOAS
    try:tags=ID3(path)
    except Exception:tags=ID3()
    title=str(metadata.get('track_title') or metadata.get('source_title') or video_id)
    tags.setall('TIT2',[TIT2(encoding=3,text=title)])
    if metadata.get('artist'):tags.setall('TPE1',[TPE1(encoding=3,text=str(metadata['artist']))])
    if metadata.get('album'):tags.setall('TALB',[TALB(encoding=3,text=str(metadata['album']))])
    tags.setall('WOAS',[WOAS(url='https://www.youtube.com/watch?v='+video_id)])
    art=metadata.get('artwork','') or ''
    if isinstance(art,str) and art.startswith(('data:image/jpeg;base64,','data:image/png;base64,')) and len(art)<750000:
        raw=base64.b64decode(art.split(',',1)[1],validate=True)
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as cover:cover.verify()
        tags.setall('APIC',[APIC(encoding=3,mime=art[5:art.index(';')],type=3,desc='Cover',data=raw)])
    checkpoint()
    tags.save(path)
    if ID3(path).get('TIT2').text[0]!=title:raise ValueError('Saved MP3 title metadata did not verify.')
    if staging and not found:
        checkpoint()
        path = publish_download(path, vault)
    register(root,video_id,title,path)
    return dict(path=str(path),existing=bool(found),provider='YouTube audio match for Spotify')
