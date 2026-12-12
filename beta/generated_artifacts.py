"""Turn a current task's verified image output into a private chat attachment."""
import hashlib
import json
from pathlib import Path
import uuid
from . import media


def collect(store,chat,message,events):
    target=store.for_chat(chat);items=[];seen=set()
    for event in events:
        artifact=event.get('artifact',{})
        if event.get('kind')!='artifact' or event.get('tool')!='adjust_image' or event.get('verified') is not True or artifact.get('kind')!='image':continue
        source=Path(artifact.get('path',''))
        if not source.is_absolute() or source.suffix.lower()!='.png' or not source.is_file() or source in seen:continue
        if not 0<source.stat().st_size<=media.MAX_ATTACHMENT_BYTES:continue
        raw=source.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=artifact.get('sha256'):continue
        from PIL import Image
        with Image.open(source) as image:image.verify()
        path=target.uploads/(uuid.uuid4().hex+'.png');path.write_bytes(raw)
        try:
            parts,note=media.prepare(path,source.name,'image')
            path.with_suffix('.png.parts.json').write_text(json.dumps(parts),encoding='utf-8')
            item=target.attach(chat,source.name,'image','image/png',path,len(raw),'Verified darker copy · '+str(source))
            items.append(item);seen.add(source)
        except Exception:path.unlink(missing_ok=True);raise
    if items:
        with target.db() as db:
            row=db.execute('SELECT attachments FROM messages WHERE id=? AND chat_id=?',(message,chat)).fetchone()
            if not row:raise KeyError('Output message not found in this chat')
            keys=json.loads(row[0])+[item['id'] for item in items]
            db.execute('UPDATE messages SET attachments=? WHERE id=?',(json.dumps(keys),message))
    return items
