"""Launch the separate V6 beta UI. Model starts on demand; CLI is unchanged."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import socket
import urllib.request
import webbrowser

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def style_windows_caption(hwnd, theme, custom_background):
    import ctypes
    from ctypes import wintypes

    if sys.platform != 'win32' or sys.getwindowsversion().build < 22000:
        return False
    from System.Windows.Forms import SystemInformation
    if SystemInformation.HighContrast:
        return False
    palette = {'light':'#e8edf5', 'dark':'#263141', 'black':'#131820'}
    background = custom_background if theme == 'custom' else palette.get(theme, palette['dark'])
    if not isinstance(background,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',background):
        return False
    red, green, blue = bytes.fromhex(background[1:])
    def linear(channel):
        value = channel / 255
        return value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4
    luminance = .2126 * linear(red) + .7152 * linear(green) + .0722 * linear(blue)
    caption = wintypes.DWORD(red | green << 8 | blue << 16)
    text = wintypes.DWORD(0x000000 if luminance > .179 else 0xffffff)
    set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
    set_attribute.argtypes = (wintypes.HWND,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD)
    set_attribute.restype = ctypes.c_long
    # DWMWA_CAPTION_COLOR and DWMWA_TEXT_COLOR keep the native caption buttons.
    results = [set_attribute(hwnd,attribute,ctypes.byref(color),ctypes.sizeof(color))
               for attribute,color in ((35,caption),(36,text))]
    return all(result == 0 for result in results)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int)
    parser.add_argument('--no-open',action='store_true')
    parser.add_argument('--desktop',action='store_true',help='Open in an optional pywebview desktop window')
    args=parser.parse_args()
    if args.port is not None and not 1024<=args.port<=65535: parser.error('Choose a port from 1024 to 65535')
    if args.port is None:
        first_port = 18866
        for candidate in range(first_port,first_port+20):
            with socket.socket() as probe:
                try: probe.bind(('127.0.0.1',candidate));args.port=candidate;break
                except OSError: pass
        if args.port is None: parser.error('Local UI ports are busy; choose --port explicitly')
    import uvicorn
    from beta.server import create_app
    url=f'http://127.0.0.1:{args.port}'
    from helpers.agent_settings import AgentSettings
    settings=AgentSettings(ROOT/'data/beta')
    if not settings.access_path.exists():
        settings.set_access('chat')
    title = 'V6 Classic'
    server=uvicorn.Server(uvicorn.Config(create_app(),host='127.0.0.1',port=args.port,log_level='warning'))
    def open_when_ready():
        for _ in range(80):
            try:
                with urllib.request.urlopen(url,timeout=.3) as response:
                    if response.status==200: break
            except OSError: time.sleep(.1)
        else: return
        webbrowser.open(url)
    if args.desktop:
        try: import webview
        except ImportError: parser.error('Desktop window needs pywebview: python -m pip install pywebview')
        webview.settings['ALLOW_DOWNLOADS']=True
        worker=threading.Thread(target=server.run,daemon=True);worker.start()
        for _ in range(100):
            if server.started:break
            if not worker.is_alive():raise RuntimeError('The local V6 server could not start.')
            time.sleep(.05)
        else:
            server.should_exit=True
            raise RuntimeError('The local V6 server did not start in time.')
        class ModelFilePicker:
            color_picker_lock = threading.Lock()

            def style_caption(self, theme, custom_background):
                if window.get_current_url() not in (url, url + '/') or not window.native:
                    return False
                return style_windows_caption(window.native.Handle.ToInt64(), theme, custom_background)

            def pick_screen_color(self):
                if window.get_current_url() not in (url, url + '/') or sys.platform != 'win32':
                    return None
                if not self.color_picker_lock.acquire(blocking=False):
                    return None
                try:
                    result = subprocess.run([sys.executable,str(ROOT/'scripts/screen_color_picker.py')],
                        cwd=ROOT, capture_output=True, text=True, check=True, timeout=90,
                        creationflags=subprocess.CREATE_NO_WINDOW)
                    color = result.stdout.strip()
                    return color if re.fullmatch(r'#[0-9a-f]{6}',color) else None
                except (OSError,subprocess.SubprocessError) as exc:
                    print(f'Screen color picker failed: {exc}',file=sys.stderr,flush=True)
                    return {'error':'The Windows color picker could not open.'}
                finally:
                    self.color_picker_lock.release()

            def notify_reply(self, title, body):
                if window.get_current_url() not in (url, url + '/'):
                    return False
                try:
                    from plyer import notification
                    notification.notify(title=str(title)[:100],message=str(body)[:190],app_name='V6',timeout=8)
                    return True
                except (ImportError,OSError,RuntimeError,NotImplementedError):
                    return False

            def choose_gguf(self):
                if window.get_current_url() not in (url, url + '/'):
                    return None
                paths = window.create_file_dialog(webview.FileDialog.OPEN, file_types=('GGUF files (*.gguf)',))
                return paths[0] if paths else None

            def choose_image_folder(self):
                if window.get_current_url() not in (url, url + '/'):
                    return None
                paths = window.create_file_dialog(webview.FileDialog.FOLDER)
                return paths[0] if paths else None

        window = webview.create_window(title,url,width=1320,height=900,min_size=(760,600),background_color='#1c1d20',text_select=True,js_api=ModelFilePicker())
        profile_root = ROOT/'data/beta'
        try: webview.start(gui='edgechromium',private_mode=False,storage_path=str(profile_root/'webview'))
        finally: server.should_exit=True;worker.join(timeout=15)
    else:
        if not args.no_open: threading.Thread(target=open_when_ready,daemon=True).start()
        print('V6 Beta: '+url,flush=True)
        server.run()


if __name__=='__main__':
    if '--desktop' in sys.argv:
        import traceback
        log=ROOT/'logs/beta/desktop-launch.log'
        log.parent.mkdir(parents=True,exist_ok=True)
        with log.open('a',encoding='utf-8',buffering=1) as output, redirect_stdout(output), redirect_stderr(output):
            try:main()
            except Exception:
                traceback.print_exc()
                raise SystemExit(1)
    else:main()
