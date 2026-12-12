"""Deterministic local brightness adjustment with verified, non-overwriting output."""
import hashlib
import json
from pathlib import Path
import tempfile
import os

name='adjust_image'
description='Make a local image darker by lowering brightness. Actually creates a new PNG, preserves transparency and verifies the saved image. Use for make this picture darker, lower its brightness, or a simple night-style brightness adjustment. This does not generate a different scene. Return the actual output path; never claim success without verified=true.'
arguments='input_path: absolute existing image path (or path alias). brightness: multiplier between 0.01 and 0.99 (default 0.55; lower is darker). output_path: optional absolute PNG path; defaults to a new <name>_darker.png beside the source. Existing files and the original are never overwritten. action: darken (optional).'


def execute(args):
    temporary=None
    try:
        from PIL import Image,ImageOps,ImageEnhance,ImageStat
        source=Path(str(args.get('input_path',args.get('path',''))).strip('\"\''))
        if not source.is_absolute() or not source.is_file():raise ValueError('input_path must be an existing absolute image path.')
        factor=float(args.get('brightness',.55))
        if not .01<=factor<1:raise ValueError('Use a brightness multiplier from 0.01 to 0.99 to darken the image.')
        output=Path(args['output_path']) if args.get('output_path') else source.with_name(source.stem+'_darker.png')
        if not output.is_absolute() or output.suffix.lower()!='.png':raise ValueError('output_path must be an absolute PNG filename.')
        if output.resolve()==source.resolve():raise ValueError('The output must be a separate copy.')
        with Image.open(source) as opened:
            image=ImageOps.exif_transpose(opened).convert('RGBA')
        alpha=image.getchannel('A');rgb=image.convert('RGB');before=ImageStat.Stat(rgb.convert('L'),mask=alpha).mean[0]
        if before==0:raise ValueError('This image is already completely black; lowering brightness cannot make it darker.')
        darker=ImageEnhance.Brightness(rgb).enhance(factor).convert('RGBA');darker.putalpha(alpha)
        output.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=output.parent,suffix='.png',prefix='.v6-darken-',delete=False) as handle:temporary=Path(handle.name)
        darker.save(temporary,format='PNG')
        with Image.open(temporary) as check:
            check.load();after=ImageStat.Stat(check.convert('L'),mask=alpha).mean[0]
            if check.size!=image.size or check.getchannel('A').tobytes()!=alpha.tobytes() or after>=before:raise ValueError('Saved image did not pass the brightness, dimensions and transparency checks.')
        target=output;index=1
        while target.exists():index+=1;target=output.with_name(output.stem+'_'+str(index)+'.png')
        # Windows rename fails rather than overwriting a target created during the race.
        if os.name=='nt':os.rename(temporary,target)
        else:os.link(temporary,target);temporary.unlink()
        temporary=None
        digest=hashlib.sha256(target.read_bytes()).hexdigest()
        from helpers.task_runtime import emit
        emit('artifact','Darker image saved and checked',tool='adjust_image',verified=True,
             artifact=dict(path=str(target),sha256=digest,kind='image',mime='image/png'))
        return json.dumps(dict(status='success',verified=True,path=str(target),brightness=factor,
                               mean_brightness_before=round(before,2),mean_brightness_after=round(after,2),sha256=digest))
    except Exception as exc:return json.dumps(dict(status='error',verified=False,error=str(exc)[:600]))
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)
