"""Bounded, local media preparation matching V6's existing multimodal protocol."""
import base64
import io
from pathlib import Path
import subprocess

IMAGE={'.png','.jpg','.jpeg','.webp','.bmp'}
VIDEO={'.mp4','.mov','.mkv','.webm','.avi'}
AUDIO={'.wav','.mp3','.m4a','.flac','.ogg','.aac','.opus'}
TEXT={'.txt','.md','.py','.json','.csv','.js','.ts','.html','.css'}
MAX_ATTACHMENT_BYTES=128*1024*1024


def kind_for(name,mime=''):
    ext=Path(name).suffix.lower()
    if ext in IMAGE: return 'image'
    if ext in AUDIO or (ext=='.webm' and mime.startswith('audio/')): return 'audio'
    if ext in VIDEO: return 'video'
    if ext in TEXT: return 'text'
    raise ValueError('Choose an image, video, audio clip, or text/code file')


def image_part(image):
    from PIL import Image,ImageOps
    image=ImageOps.exif_transpose(image).convert('RGB');image.thumbnail((1280,1280),Image.Resampling.LANCZOS)
    output=io.BytesIO();image.save(output,format='JPEG',quality=85)
    return dict(type='image_url',image_url=dict(url='data:image/jpeg;base64,'+base64.b64encode(output.getvalue()).decode()))


def decode_audio(path,seconds=60):
    command=['ffmpeg','-v','error','-nostdin','-i',str(path),'-t',str(seconds),'-vn','-ac','1','-ar','16000','-f','f32le','pipe:1']
    result=subprocess.run(command,capture_output=True,timeout=45,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode or not result.stdout: raise ValueError('Could not decode the audio track locally')
    if len(result.stdout)>seconds*16000*4+64000: raise ValueError('Decoded audio exceeds the clip limit')
    return result.stdout


def prepare(path,name,kind):
    path=Path(path)
    if kind=='image':
        from PIL import Image
        try:
            with Image.open(path) as image: return [image_part(image)],'Image resized to fit local vision context'
        except OSError as exc: raise ValueError('This image could not be decoded. Try a PNG or JPEG file.') from exc
    if kind=='text':
        with path.open('rb') as source:raw=source.read(MAX_ATTACHMENT_BYTES+1)
        if len(raw)>MAX_ATTACHMENT_BYTES:raise ValueError('Text attachments must be at most 128 MB')
        text=raw.decode('utf-8',errors='replace')
        note=f'Local text file · {len(text):,} characters'
        if len(text)>40000:note+=' · model context limit still applies'
        return [dict(type='text',text=f'Attachment {name}:\n{text}')],note
    if kind=='audio':
        raw=decode_audio(path)
        # MtpBackend converts the maintained RAW_AUDIO_FLOATS representation to native input_audio.
        part=dict(type='image_url',image_url=dict(url='data:audio/wav;base64,'+
                     base64.b64encode(b'RAW_AUDIO_FLOATS:'+raw).decode()))
        return [dict(type='text',text=f'Audio attachment {name}; first {len(raw)/64000:.1f} seconds.'),part],'Audio: up to the first 60 seconds'
    if kind=='video':
        import cv2
        from PIL import Image
        cap=cv2.VideoCapture(str(path));parts=[]
        try:
            total=int(cap.get(cv2.CAP_PROP_FRAME_COUNT));fps=cap.get(cv2.CAP_PROP_FPS)
            if not cap.isOpened() or total<1 or fps<=0: raise ValueError('Could not read this video locally')
            for i in range(min(6,total)):
                index=round(i*(total-1)/max(1,min(6,total)-1));cap.set(cv2.CAP_PROP_POS_FRAMES,index)
                ok,frame=cap.read()
                if not ok: continue
                parts.extend([dict(type='text',text=f'Video frame at {index/fps:.2f}s'),image_part(Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)))])
            if not parts: raise ValueError('Video contained no readable frames')
        finally: cap.release()
        count=len(parts)//2
        parts.insert(0,dict(type='text',text=f'Video attachment {name}: {count} sampled frames over {total/fps:.1f}s. These are samples, not continuous video.'))
        return parts,f'{count} sampled video frames; audio track is not included'
    raise ValueError('Unsupported attachment')
