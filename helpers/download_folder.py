"""Download destination preferences, independent of Music ripper's catalog."""
import os
from pathlib import Path


def default_download_folder():
    if os.name=='nt':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as key:
                value,_=winreg.QueryValueEx(key,'{374DE290-123F-4565-9164-39C4925E467B}')
            return Path(os.path.expandvars(value)).resolve()
        except OSError:pass
    return Path.home()/'Downloads'


def validate_download_folder(value):
    if not str(value).strip():return default_download_folder()
    if '\x00' in str(value):raise ValueError('Enter a valid folder path.')
    path=Path(str(value).strip()).expanduser()
    if not path.is_absolute():raise ValueError('Enter a full, absolute folder path.')
    path=path.resolve()
    for parent in (path,*path.parents):
        if parent.exists():
            if not parent.is_dir():raise ValueError('The download path contains a file instead of a folder.')
            if not os.access(parent,os.W_OK):raise ValueError('The download folder is not writable.')
            break
    return path
