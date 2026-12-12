"""Known Python dependencies for built-in tools; never install model-supplied names."""
import asyncio
from importlib import invalidate_caches
from importlib.util import find_spec
import subprocess
import sys

WINDOWS_MEDIA=(('winrt-Windows.Media.Control','winrt.windows.media.control'),
               ('winrt-Windows.Media','winrt.windows.media'),
               ('winrt-Windows.Storage.Streams','winrt.windows.storage.streams'))
DEPENDENCIES={
    'web_search':(('ddgs','ddgs'),),
    'control_desktop':(('pywin32','win32gui'),('psutil','psutil')),
    'control_phone':(('Pillow','PIL'),),
    'control_browser':(('playwright','playwright'),),
    'control_player':WINDOWS_MEDIA,
    'media_menu':WINDOWS_MEDIA,
    'control_supersonic':(*WINDOWS_MEDIA,('pywin32','win32api'),('comtypes','comtypes'),('pycaw','pycaw')),
    'play_music':(*WINDOWS_MEDIA,('pywin32','win32api')),
    'control_webcam':(('opencv-python','cv2'),),
    'control_lights':(('aiohttp','aiohttp'),('hubspace-async','hubspace_async'),('numpy','numpy'),
                      ('PyAudioWPatch','pyaudiowpatch')),
    'convert_image':(('Pillow','PIL'),('pillow-heif','pillow_heif')),
    'adjust_image':(('Pillow','PIL'),),
    'system_monitor':(('psutil','psutil'),),
    'nas_library':(('httpx','httpx'),('pywin32','win32crypt')),
    'get_weather':(('httpx','httpx'),),
    'music_downloader':(('yt-dlp','yt_dlp'),),
    'rip_media':(('yt-dlp','yt_dlp'),),
}


def installed(module):
    try:
        spec=find_spec(module)
        return spec is not None and spec.loader is not None
    except (ImportError,ValueError):
        return False


def packages(tool):
    return [dict(name=dist,installed=installed(module))
            for dist,module in DEPENDENCIES.get(tool,())
            if not dist.lower().startswith(('pywin32','winrt-','comtypes','pycaw','pyaudiowpatch')) or sys.platform=='win32']


async def install(tool):
    missing=[entry['name'] for entry in packages(tool) if not entry['installed']]
    if not missing:return packages(tool)
    options={'creationflags':subprocess.CREATE_NO_WINDOW} if sys.platform=='win32' else {}
    process=await asyncio.create_subprocess_exec(
        sys.executable,'-m','pip','--isolated','install','--disable-pip-version-check',
        '--no-input','--only-binary=:all:',*missing,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**options)
    try:
        code=await asyncio.wait_for(process.wait(),180)
    finally:
        if process.returncode is None:
            try: process.kill()
            except ProcessLookupError: pass
            await process.wait()
    if code:
        raise ValueError('pip could not install the packages. Check your connection and Python environment, then retry.')
    invalidate_caches()
    return packages(tool)
