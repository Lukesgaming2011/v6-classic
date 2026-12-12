"""Selectable local speech synthesis engines."""
import sys


def windows_voices():
    if sys.platform != 'win32':
        return []
    import pythoncom
    from win32com.client import Dispatch
    pythoncom.CoInitialize()
    try:
        return [(token.Id,token.GetDescription()) for token in Dispatch('SAPI.SpVoice').GetVoices()]
    finally:
        pythoncom.CoUninitialize()


def synthesize_windows(text,path,voice=''):
    import pythoncom
    from win32com.client import Dispatch
    pythoncom.CoInitialize()
    try:
        speaker=Dispatch('SAPI.SpVoice')
        if voice:
            token=next((token for token in speaker.GetVoices() if token.Id==voice),None)
            if token is None:
                raise ValueError('The selected Windows voice is no longer installed.')
            speaker.Voice=token
        stream=Dispatch('SAPI.SpFileStream')
        stream.Open(str(path.resolve()),3)
        try:
            speaker.AudioOutputStream=stream
            speaker.Speak(text,16)  # Treat user text as plain text, never SSML.
        finally:
            stream.Close()
    finally:
        pythoncom.CoUninitialize()
