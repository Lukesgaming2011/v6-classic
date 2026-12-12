"""USB-only scrcpy launch, scoped to V6's own mirror process."""
import os
from pathlib import Path
import subprocess
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
_lock=threading.Lock()
_process=None


def executable():
    candidates=[ROOT/'runtime/scrcpy/scrcpy.exe',
                ROOT/'scrcpy-win64-v4.1/scrcpy.exe',
                ROOT/'scrcpy-win64-v4.1/scrcpy-win64-v4.1/scrcpy.exe']
    for path in candidates:
        if path.is_file():return path
    raise ValueError('The bundled scrcpy executable is missing from runtime/scrcpy.')


def usb_device():
    from tools.control_phone import _run_adb
    code,text,_=_run_adb(['-d','get-serialno'],timeout=3)
    if code or not text.strip() or text.strip() in ('unknown','unauthorized'):
        raise ValueError('Connect and authorize one phone by USB to mirror its screen.')
    return text.strip()


def connected():
    try:usb_device();return True
    except (ValueError,OSError):return False


def execute(action='start'):
    global _process
    with _lock:
        running=_process is not None and _process.poll() is None
        if action=='status':return dict(status='success',running=running)
        if action=='stop':
            if running:
                _process.terminate()
                try:_process.wait(timeout=3)
                except subprocess.TimeoutExpired:return dict(status='error',verified=False,error='The V6 mirror has not closed yet.')
            _process=None
            return dict(status='success',verified=True,running=False,note='V6 phone mirror closed.')
        if action!='start':return dict(status='error',verified=False,error='Unknown mirror action.')
        try:
            serial=usb_device()
            if running:return dict(status='success',verified=True,running=True,note='The V6 phone mirror is already running.')
            exe=executable();logdir=ROOT/'logs/phone-mirror';logdir.mkdir(parents=True,exist_ok=True)
            # Native screen window is visible; CREATE_NO_WINDOW hides only the
            # unwanted console. Keep the phone's audio on its current device.
            with (logdir/'scrcpy.log').open('ab') as log:
                _process=subprocess.Popen([str(exe),'--serial',serial,'--window-title','V6 · Phone','--no-audio'],
                    cwd=exe.parent,stdin=subprocess.DEVNULL,stdout=log,stderr=log,
                    env=dict(os.environ,ADB=str(exe.parent/'adb.exe')),
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            time.sleep(1)
            if _process.poll() is not None:
                return dict(status='error',verified=False,running=False,error='scrcpy could not open the mirror. Check logs/phone-mirror/scrcpy.log.')
            return dict(status='success',verified=True,running=True,note='scrcpy is running in a separate V6 · Phone window.')
        except (ValueError,OSError) as exc:
            return dict(status='error',verified=False,running=False,error=str(exc))
