"""Isolated downloader. JSON events on stdout; no browser cookies or credentials."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from helpers.ripper_video import download


def emit(data):print(json.dumps(data),flush=True)

class DownloadCancelled(Exception):
    pass


def checkpoint():
    flag = os.environ.get('V6_DOWNLOAD_CANCEL_FLAG')
    if flag and Path(flag).is_file():
        raise DownloadCancelled()


if __name__=='__main__':
    try:
        from helpers.ripper_video import settings
        root = Path(sys.argv[1])
        vault, _ = settings(root, Path(sys.argv[3]) if len(sys.argv)>3 else None)
        checkpoint()
        vault.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix='.v6-download-', dir=vault) as staging:
            options = dict(output_dir=vault, staging=Path(staging), checkpoint=checkpoint)
            if len(sys.argv)>4:
                from helpers.ripper_audio import download as download_audio
                metadata=json.loads(Path(sys.argv[4]).read_text(encoding='utf-8'))
                result=download_audio(root,sys.argv[2],metadata,emit,**options)
            else:
                result=download(root,sys.argv[2],emit,**options)
        emit({'state':'completed','percent':100,**result})
    except DownloadCancelled:
        emit({'state':'cancelled','error':None})
    except Exception as exc:
        # A downloader may wrap an exception raised by a progress hook.
        try: checkpoint()
        except DownloadCancelled: emit({'state':'cancelled','error':None})
        else: emit({'state':'failed','error':str(exc)[:700]})
