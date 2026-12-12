import os
import re
import sys
import tempfile
import time
import warnings
import logging
import threading
from pathlib import Path
import importlib.util

# Check if libraries are available (Lazy loaded on demand to prevent 4.5s torch/kokoro cold boot freeze)
VOICE_SUPPORT_AVAILABLE = True
VOICE_IMPORT_ERROR = None

# Styling placeholders (will be updated by the main script)
COLOR_GRAY = ""
COLOR_GREEN = ""
COLOR_CYAN = ""
COLOR_RED = ""
COLOR_YELLOW = ""
COLOR_RESET = ""

TTS_VOICE = "af_bella"
WHISPER_MODEL = "small"
VOICE_SETTINGS = {}
whisper_model = None
whisper_lock = threading.Lock()
synthesis_lock = threading.Lock()
playback_lock = threading.RLock()
last_voice_error = None


def configure(settings=None):
    """Configure local voice without opening a microphone or loading a model."""
    global VOICE_SETTINGS, TTS_VOICE, WHISPER_MODEL
    VOICE_SETTINGS = dict(settings or {})
    TTS_VOICE = VOICE_SETTINGS.get('tts_voice', 'af_bella')
    WHISPER_MODEL = VOICE_SETTINGS.get('whisper_model', 'small')


def voice_status():
    return dict(backend='local CPU: Kokoro + Whisper', voice=TTS_VOICE,
                whisper_model=WHISPER_MODEL, playing=is_tts_playing(),
                input_device=VOICE_SETTINGS.get('input_device'),
                dependencies={m:importlib.util.find_spec(m) is not None
                              for m in ('kokoro', 'whisper', 'sounddevice', 'soundfile')},
                last_error=last_voice_error)

tts_pipeline = None
tts_lock = threading.Lock()
tts_stop_event = threading.Event()
tts_playback_thread = None

def stop_tts():
    if not VOICE_SUPPORT_AVAILABLE:
        return
    tts_stop_event.set()
    try:
        import winsound
        winsound.PlaySound(None, winsound.SND_PURGE)
    except Exception:
        pass

def is_tts_playing() -> bool:
    global tts_playback_thread
    return tts_playback_thread is not None and tts_playback_thread.is_alive()

def get_tts_pipeline():
    global tts_pipeline
    if not VOICE_SUPPORT_AVAILABLE:
        return None
    with tts_lock:
        if tts_pipeline is None:
            is_main = threading.current_thread() == threading.main_thread()
            if is_main:
                print(f"\n{COLOR_GRAY}[System: Initializing Kokoro TTS pipeline with voice '{TTS_VOICE}'...]{COLOR_RESET}", end="", flush=True)
                
            logging.getLogger("huggingface_hub").setLevel(logging.ERROR)
            
            try:
                from loguru import logger
                logger.disable("kokoro")
            except ImportError:
                pass
            
            # Explicit local paths prevent Hub lookups/downloads during speech.
            # Check this before KPipeline: Misaki otherwise downloads its spaCy model.
            if importlib.util.find_spec('en_core_web_sm') is None:
                raise RuntimeError('Local English phonemizer missing: install en_core_web_sm first')
            from huggingface_hub import hf_hub_download
            from kokoro import KPipeline, KModel
            repo = 'hexgrad/Kokoro-82M'
            config = hf_hub_download(repo_id=repo, filename='config.json', local_files_only=True)
            weights = hf_hub_download(repo_id=repo, filename='kokoro-v1_0.pth', local_files_only=True)
            voice = hf_hub_download(repo_id=repo, filename=f'voices/{TTS_VOICE}.pt', local_files_only=True)
            import warnings
            with warnings.catch_warnings():
                warnings.filterwarnings('ignore', message=r'dropout option adds dropout after all but last recurrent layer.*num_layers=1', category=UserWarning, module=r'torch\.nn\.modules\.rnn')
                warnings.filterwarnings('ignore', message=r'`torch\.nn\.utils\.weight_norm` is deprecated.*', category=FutureWarning, module=r'torch\.nn\.utils\.weight_norm')
                model = KModel(repo_id=repo, config=config, model=weights).to('cpu').eval()
            pipeline = KPipeline(lang_code='a', repo_id=repo, model=model, device='cpu')
            pipeline.voices[TTS_VOICE] = pipeline.load_voice(voice)
            tts_pipeline = pipeline
            
            if is_main:
                print(f" {COLOR_GREEN}done.{COLOR_RESET}")
    return tts_pipeline


def get_whisper_model():
    """Keep one CPU recognizer; never download weights while listening."""
    global whisper_model
    with whisper_lock:
        if whisper_model is None:
            import whisper
            default = Path(os.getenv('XDG_CACHE_HOME', str(Path.home()/'.cache'))) / 'whisper'
            root = Path(VOICE_SETTINGS.get('whisper_cache', str(default)))
            candidate = Path(str(WHISPER_MODEL)).expanduser()
            path = candidate if candidate.is_file() else root / (str(WHISPER_MODEL)+'.pt')
            if not path.is_file():
                raise RuntimeError(f'Local Whisper weights missing: {path}. Download them before using voice input.')
            whisper_model = whisper.load_model(str(path), device='cpu')
        return whisper_model


def transcribe_audio(audio, sample_rate=16000):
    """Transcribe a local array or WAV file without ffmpeg or a cloud service."""
    import numpy as np
    if isinstance(audio, (str, os.PathLike)):
        import soundfile as sf
        audio, sample_rate = sf.read(audio, dtype='float32', always_2d=False)
    samples = np.asarray(audio, dtype=np.float32)
    if samples.ndim == 2:
        samples = samples.mean(axis=1)
    if samples.ndim != 1 or not np.isfinite(samples).all() or sample_rate <= 0:
        raise ValueError('Supply finite mono/stereo audio and a positive sample rate')
    if len(samples) == 0 or float(np.max(np.abs(samples))) < 1e-5:
        return ''
    if sample_rate != 16000:
        from scipy.signal import resample_poly
        from math import gcd
        divisor = gcd(int(sample_rate), 16000)
        samples = resample_poly(samples, 16000//divisor, int(sample_rate)//divisor).astype(np.float32)
    model = get_whisper_model()
    with whisper_lock:
        result = model.transcribe(samples, fp16=False, language=VOICE_SETTINGS.get('language', 'en'),
                                  condition_on_previous_text=False, temperature=0.0)
    return result.get('text', '').strip()


def cached_preview_voices():
    from huggingface_hub.constants import HF_HUB_CACHE
    snapshots=Path(HF_HUB_CACHE)/'models--hexgrad--Kokoro-82M'/'snapshots'
    return sorted({path.stem for path in snapshots.glob('*/voices/*.pt')
                   if path.is_file() and re.fullmatch(r'a[fm]_[a-z0-9_]+',path.stem)})


def synthesize_to_file(text, path, voice=None):
    """Render local Kokoro audio for diagnostics, without playing or recording."""
    import soundfile as sf
    cleaned = clean_text_for_tts(text)
    if not cleaned:
        raise ValueError('No speakable text')
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    pipeline = get_tts_pipeline()
    frames = 0
    with synthesis_lock, sf.SoundFile(str(path), mode='w', samplerate=24000, channels=1, subtype='PCM_16') as stream:
        selected=voice or TTS_VOICE
        if voice and selected not in pipeline.voices:
            from huggingface_hub import hf_hub_download
            cached=hf_hub_download('hexgrad/Kokoro-82M',filename=f'voices/{selected}.pt',local_files_only=True)
            pipeline.voices[selected]=pipeline.load_voice(cached)
        for _, _, audio in pipeline(cleaned, voice=selected, speed=1.0):
            if hasattr(audio, 'detach'):
                audio = audio.detach().cpu().numpy()
            stream.write(audio)
            frames += len(audio)
    if not frames:
        raise RuntimeError('Kokoro returned no audio')
    return dict(path=str(path), frames=frames, sample_rate=24000, seconds=frames/24000)

def clean_text_for_tts(text: str) -> str:
    # Remove code blocks and backticks
    text = re.sub(r'```[\s\S]*?```', '', text)
    text = re.sub(r'`[^`]*`', '', text)
    # Remove thoughts and internal channels
    text = re.sub(r'<thought>.*?</thought>', '', text, flags=re.DOTALL)
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)
    # Remove tool calls/tags
    text = re.sub(r'<<TOOL:[\s\S]*?<<END_TOOL>>', '', text)
    text = re.sub(r'<\|tool_call>[\s\S]*?<tool_call\|>', '', text)
    text = re.sub(r'<\|channel>thought[\s\S]*?<channel\|>', '', text)
    text = re.sub(r'<<END_TOOL>>', '', text)
    # Remove HTML/XML-like tags
    text = re.sub(r'<[^>]+>', '', text)
    # Remove markdown link syntax
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    # Remove markdown bold/italic asterisks
    text = re.sub(r'[*_#]', '', text)
    # Clean up multiple whitespaces
    text = re.sub(r'\s+', ' ', text).strip()
    return text

def _fallback_sapi_tts(clean_text: str, stop_event=None):
    """Native Windows SAPI5 fallback if neural Kokoro pipeline is unavailable or busy."""
    try:
        import subprocess
        script = ("[Console]::InputEncoding = [System.Text.Encoding]::UTF8; "
                  "Add-Type -AssemblyName System.Speech; "
                  "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "try { $s.Rate = 1; $s.Speak([Console]::In.ReadToEnd()) } finally { $s.Dispose() }")
        # Speech is stdin data, never interpolated into PowerShell source.
        process = subprocess.Popen(['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            process.stdin.write(clean_text.encode('utf-8')); process.stdin.close()
            deadline = time.monotonic()+120
            while process.poll() is None:
                if (stop_event and stop_event.is_set()) or time.monotonic() > deadline:
                    process.terminate(); break
                time.sleep(.05)
        finally:
            if process.poll() is None: process.terminate()
            process.wait(timeout=5)
    except Exception:
        pass

def play_tts(text: str):
    global tts_playback_thread, tts_stop_event
    # Stop any active playback first
    with playback_lock:
        stop_tts()
        # Never clear the previous worker's cancellation event.
        tts_stop_event = threading.Event()
        stop_event = tts_stop_event
    
    def playback_worker():
        global last_voice_error
        import tempfile
        import winsound
        import soundfile as sf
        import time
        
        cleaned_text = clean_text_for_tts(text)
        if not cleaned_text:
            return
            
        try:
            if not VOICE_SUPPORT_AVAILABLE:
                _fallback_sapi_tts(cleaned_text, stop_event)
                return

            pipeline = get_tts_pipeline()
            if pipeline is None:
                _fallback_sapi_tts(cleaned_text, stop_event)
                return

            # A cancelled worker cannot overlap inference with its replacement.
            def chunks():
                with synthesis_lock:
                    if stop_event.is_set(): return
                    yield from pipeline(cleaned_text, voice=TTS_VOICE, speed=1.0)
            generator = chunks()
            played_any = False

            for idx, (gs, ps, audio) in enumerate(generator):
                if stop_event.is_set():
                    break
                    
                tmp_file = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
                tmp_path = tmp_file.name
                tmp_file.close()
                try:
                    if hasattr(audio, 'detach'):
                        audio = audio.detach().cpu().numpy()
                    sf.write(tmp_path, audio, 24000)
                    if stop_event.is_set():
                        break
                        
                    winsound.PlaySound(tmp_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
                    played_any = True
                    
                    duration = len(audio) / 24000.0
                    start_time = time.time()
                    while time.time() - start_time < duration:
                        if stop_event.is_set():
                            winsound.PlaySound(None, winsound.SND_PURGE)
                            break
                        time.sleep(0.05)
                finally:
                    try:
                        os.remove(tmp_path)
                    except Exception:
                        pass

            if not played_any and not stop_event.is_set():
                _fallback_sapi_tts(cleaned_text, stop_event)
        except Exception as exc:
            last_voice_error = f'{type(exc).__name__}: {exc}'
            if not stop_event.is_set():
                print(f'\n[Local voice: Kokoro unavailable ({exc}); using Windows speech.]')
                _fallback_sapi_tts(cleaned_text, stop_event)
            
    with playback_lock:
        tts_playback_thread = threading.Thread(target=playback_worker, daemon=True)
        tts_playback_thread.start()

def record_mic_input(sample_rate=16000) -> str:
    global last_voice_error
    try:
        stop_tts()
        return _record_mic_input(sample_rate)
    except Exception as exc:
        last_voice_error = f'{type(exc).__name__}: {exc}'
        print(f'\n[Local microphone unavailable: {exc}]')
        return ''


def _record_mic_input(sample_rate=16000) -> str:
    if not VOICE_SUPPORT_AVAILABLE:
        print(f"\n{COLOR_RED}[System Error: Voice support dependencies are not available: {VOICE_IMPORT_ERROR}]{COLOR_RESET}")
        return ""
        
    import sounddevice as sd
    import numpy as np
    import msvcrt
    
    print(f"\n{COLOR_CYAN}[System: Listening... Speak now (recording stops automatically after silence or press ENTER)]{COLOR_RESET} ", end="", flush=True)
    
    recording = []
    
    # Simple speech activity detection parameters
    threshold = float(VOICE_SETTINGS.get('speech_threshold', 0.015))
    silence_limit = float(VOICE_SETTINGS.get('silence_seconds', 1.6))
    max_seconds = min(120, max(1, float(VOICE_SETTINGS.get('max_record_seconds', 30))))
    
    state = {
        'has_spoken': False,
        'silence_start': None,
        'stop_recording': False
    }
    
    def callback(indata, frames, time_info, status):
        recording.append(indata.copy())
        
        # Calculate root-mean-square energy
        rms = np.sqrt(np.mean(indata**2))
        current_time = time.time()
        
        if not state['has_spoken']:
            if rms > threshold:
                state['has_spoken'] = True
                state['silence_start'] = None
        else:
            if rms < threshold:
                if state['silence_start'] is None:
                    state['silence_start'] = current_time
                elif current_time - state['silence_start'] > silence_limit:
                    state['stop_recording'] = True
            else:
                state['silence_start'] = None
                
    stream = sd.InputStream(samplerate=sample_rate, channels=1, dtype='float32', callback=callback,
                            device=VOICE_SETTINGS.get('input_device'))
    start_time = time.time()
    
    with stream:
        while not state['stop_recording']:
            if time.time() - start_time >= max_seconds:
                break
            # Timeout: if no speech is detected within 6 seconds, stop
            if not state['has_spoken'] and (time.time() - start_time > 6.0):
                break
                
            # Allow manual override via Enter key
            if msvcrt.kbhit():
                key = msvcrt.getch()
                if key in (b'\r', b'\n'):  # Enter key
                    break
                    
            time.sleep(0.05)
        
    if not recording or not state['has_spoken']:
        return ""
        
    audio_data = np.concatenate(recording, axis=0)
    
    try:
        print(f"{COLOR_GRAY}[System: Transcribing voice locally...]{COLOR_RESET}", end="", flush=True)
        
        logging.getLogger("whisper").setLevel(logging.ERROR)
        
        transcription = transcribe_audio(audio_data, sample_rate)
        print(f" {COLOR_GREEN}done.{COLOR_RESET}\n")
        return transcription
    except Exception as e:
        global last_voice_error
        last_voice_error = f'{type(e).__name__}: {e}'
        print(f" {COLOR_RED}failed ({e}).{COLOR_RESET}\n")
        return ""

def preload_tts_background(tts_enabled):
    if not VOICE_SUPPORT_AVAILABLE or not tts_enabled:
        return
    def preload():
        global last_voice_error
        try: get_tts_pipeline()
        except Exception as exc: last_voice_error = f'{type(exc).__name__}: {exc}'
    preload_thread = threading.Thread(target=preload, daemon=True)
    preload_thread.start()
