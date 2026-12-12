import os
import re
import ctypes
import urllib.parse
import urllib.request
import subprocess
import numpy as np
from llama_cpp.llama_chat_format import Gemma4ChatHandler, Qwen25VLChatHandler, suppress_stdout_stderr

# Styling colors for output logging
COLOR_GREEN = "\033[32m"
COLOR_CYAN = "\033[36m"
COLOR_RESET = "\033[0m"

# Centralized configuration defaults
script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
config_path = os.path.join(project_dir, "config.json")
CONFIG_VIDEO_FRAMES = 16
CONFIG_FRAME_MAX_DIM = 768

if os.path.exists(config_path):
    try:
        import json
        with open(config_path, "r", encoding="utf-8-sig") as cf:
            _cfg = json.load(cf)
            CONFIG_VIDEO_FRAMES = int(_cfg.get("multimodal", {}).get("video_frames", 16))
            CONFIG_FRAME_MAX_DIM = int(_cfg.get("multimodal", {}).get("frame_max_dimension", 768))
    except Exception:
        pass

# 32x32 neutral solid PNG placeholder used if an image resource from chat history is missing or deleted
PLACEHOLDER_IMAGE_PNG = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00 \x00\x00\x00 \x08\x02\x00\x00\x00\xfc\x18\xed\xa3'
    b'\x00\x00\x007IDATx\x9c\xed\xd1\xc1\r\x000\x08\xc3\xc0\x94\xc93zG0\x1f~\xbe\x01\x82d^\xdb\\\x9a\xd3\xf5'
    b'x`\xc1\x1f \x13!\x13!\x13!\x13!\x13!\x13!\x13!\x13\x85|\xbe=\x01\xc0\xf9\x1c\xb96\x00\x00\x00\x00IEND\xaeB`\x82'
)

def safe_load_image_bytes(image_url: str) -> bytes:
    """Safely loads image bytes from data URI, local Windows path, file URI, or remote URL without crashing on missing files."""
    if not image_url or not isinstance(image_url, str):
        return PLACEHOLDER_IMAGE_PNG

    image_url = image_url.strip().strip("'\"")

    if image_url.startswith("data:"):
        try:
            import base64
            return base64.b64decode(image_url.split(",", 1)[1])
        except Exception:
            return PLACEHOLDER_IMAGE_PNG

    # Direct Windows local path (e.g. C:\... or \\...) or relative path
    if (len(image_url) > 1 and image_url[1] == ":") or image_url.startswith(("\\\\", "//", "\\", "/")):
        try:
            if os.path.exists(image_url) and os.path.isfile(image_url):
                with open(image_url, "rb") as f:
                    return f.read()
            else:
                print(f"\n{COLOR_CYAN}[Multimodal Guard: Local image '{image_url}' not found on disk. Using neutral placeholder.]{COLOR_RESET}")
                return PLACEHOLDER_IMAGE_PNG
        except Exception as e:
            print(f"\n{COLOR_CYAN}[Multimodal Guard: Error reading '{image_url}' ({e}). Using neutral placeholder.]{COLOR_RESET}")
            return PLACEHOLDER_IMAGE_PNG

    # file: URI
    if image_url.startswith("file:"):
        try:
            import urllib.parse
            parsed = urllib.parse.urlparse(image_url)
            path = urllib.request.url2pathname(parsed.path)
            if os.name == 'nt' and path.startswith('\\') and len(path) > 2 and path[2] == ':':
                path = path.lstrip('\\')
            if os.path.exists(path) and os.path.isfile(path):
                with open(path, "rb") as f:
                    return f.read()
            else:
                print(f"\n{COLOR_CYAN}[Multimodal Guard: Image '{path}' no longer exists on disk. Using neutral placeholder.]{COLOR_RESET}")
                return PLACEHOLDER_IMAGE_PNG
        except Exception as e:
            print(f"\n{COLOR_CYAN}[Multimodal Guard: Error reading file URI '{image_url}' ({e}). Using neutral placeholder.]{COLOR_RESET}")
            return PLACEHOLDER_IMAGE_PNG

    # HTTP/HTTPS Remote URL
    if image_url.startswith(("http://", "https://")):
        try:
            import urllib.request
            req = urllib.request.Request(image_url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=5) as f:
                return f.read()
        except Exception as e:
            print(f"\n{COLOR_CYAN}[Multimodal Guard: Image at '{image_url}' could not be accessed ({e}). Using neutral placeholder.]{COLOR_RESET}")
            return PLACEHOLDER_IMAGE_PNG

    # General local fallback
    try:
        if os.path.exists(image_url) and os.path.isfile(image_url):
            with open(image_url, "rb") as f:
                return f.read()
    except Exception:
        pass

    return PLACEHOLDER_IMAGE_PNG

# Globally patch llama_cpp chat handlers to prevent unhandled URLErrors
try:
    import llama_cpp.llama_chat_format as _lcf
    if hasattr(_lcf, "Gemma4ChatHandler"):
        _lcf.Gemma4ChatHandler._load_image = staticmethod(safe_load_image_bytes)
        _lcf.Gemma4ChatHandler.load_image = staticmethod(safe_load_image_bytes)
    if hasattr(_lcf, "Qwen25VLChatHandler"):
        _lcf.Qwen25VLChatHandler._load_image = staticmethod(safe_load_image_bytes)
        _lcf.Qwen25VLChatHandler.load_image = staticmethod(safe_load_image_bytes)
except Exception:
    pass

class CustomGemma4ChatHandler(Gemma4ChatHandler):
    def count_prompt_tokens(self, llama, messages):
        # Tokenization can retain native audio state. Use a separate CPU context
        # so budget checking cannot disturb the GPU inference context.
        counter = type(self)(self.clip_model_path, verbose=False, use_gpu=False)
        try:
            with suppress_stdout_stderr(disable=False):
                return counter._count_native_prompt_tokens(llama, messages)
        finally:
            if counter.mtmd_ctx is not None:
                counter._mtmd_cpp.mtmd_free(counter.mtmd_ctx)
                counter.mtmd_ctx = None
            counter._audio_sample_buffers = []

    def _count_native_prompt_tokens(self, llama, messages):
        """Native mtmd preflight without evaluation or changing the KV cache."""
        import jinja2
        from jinja2.sandbox import ImmutableSandboxedEnvironment
        from llama_cpp.llama_chat_format import Jinja2ChatFormatter
        self._init_mtmd_context(llama)
        urls = self.get_image_urls(messages)
        marker = self._mtmd_cpp.mtmd_default_marker().decode('utf-8')
        env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True,
            extensions=[Jinja2ChatFormatter.IgnoreGenerationTags, jinja2.ext.loopcontrols])
        env.filters['tojson'] = Jinja2ChatFormatter.tojson
        def raise_exception(message):
            raise ValueError(message)
        text = env.from_string(self._get_chat_template(llama)).render(
            messages=self._get_template_messages(messages, marker), add_generation_prompt=True,
            eos_token=self._decode_token_piece(llama.detokenize([llama.token_eos()])),
            bos_token=self._decode_token_piece(llama.detokenize([llama.token_bos()])),
            raise_exception=raise_exception, functions=None, function_call=None,
            tools=None, tool_choice=None, strftime_now=Jinja2ChatFormatter.strftime_now)
        text = self._postprocess_template_text(text, urls, marker)
        bitmaps = []
        chunks = None
        try:
            for url in urls:
                bitmaps.append(self._create_bitmap_from_bytes(self.load_image(url)))
            raw = text.encode('utf-8')
            input_text = self._mtmd_cpp.mtmd_input_text()
            input_text.text = raw
            input_text.text_len = len(raw)
            input_text.add_special = True
            input_text.parse_special = True
            chunks = self._mtmd_cpp.mtmd_input_chunks_init()
            if chunks is None:
                raise ValueError('Failed to initialize media token counter')
            bitmap_array = (self._mtmd_cpp.mtmd_bitmap_p_ctypes * len(bitmaps))(*bitmaps)
            result = self._mtmd_cpp.mtmd_tokenize(self.mtmd_ctx, chunks, ctypes.byref(input_text), bitmap_array, len(bitmaps))
            if result != 0:
                raise ValueError(f'Native media tokenization failed: {result}')
            return sum(self._mtmd_cpp.mtmd_input_chunk_get_n_tokens(
                self._mtmd_cpp.mtmd_input_chunks_get(chunks, i))
                for i in range(self._mtmd_cpp.mtmd_input_chunks_size(chunks)))
        finally:
            if chunks is not None:
                self._mtmd_cpp.mtmd_input_chunks_free(chunks)
            for bitmap in bitmaps:
                self._mtmd_cpp.mtmd_bitmap_free(bitmap)

    def __call__(self, *args, **kwargs):
        try:
            with suppress_stdout_stderr(disable=self.verbose):
                return super().__call__(*args, **kwargs)
        finally:
            self._audio_sample_buffers = []

    def load_image(self, image_url: str) -> bytes:
        return self._load_image(image_url)

    @staticmethod
    def _load_image(image_url: str) -> bytes:
        return safe_load_image_bytes(image_url)

    def _create_bitmap_from_bytes(self, image_bytes: bytes):
        if image_bytes.startswith(b"RAW_AUDIO_FLOATS:"):
            samples_bytes = image_bytes[len(b"RAW_AUDIO_FLOATS:"):]
            samples = np.frombuffer(samples_bytes, dtype=np.float32)
            n_samples = len(samples)
            c_float_array = (ctypes.c_float * n_samples)(*samples)
            if not hasattr(self, '_audio_sample_buffers'):
                self._audio_sample_buffers = []
            self._audio_sample_buffers.append(c_float_array)
            with suppress_stdout_stderr(disable=self.verbose):
                bitmap = self._mtmd_cpp.mtmd_bitmap_init_from_audio(
                    n_samples,
                    c_float_array
                )
            if bitmap is None:
                raise ValueError("Failed to create audio bitmap from samples")
            return bitmap
        return super()._create_bitmap_from_bytes(image_bytes)

class CustomQwen25VLChatHandler(Qwen25VLChatHandler):
    def __call__(self, *args, **kwargs):
        try:
            with suppress_stdout_stderr(disable=self.verbose):
                return super().__call__(*args, **kwargs)
        finally:
            self._audio_sample_buffers = []

    def load_image(self, image_url: str) -> bytes:
        return self._load_image(image_url)

    @staticmethod
    def _load_image(image_url: str) -> bytes:
        return safe_load_image_bytes(image_url)

    def _create_bitmap_from_bytes(self, image_bytes: bytes):
        if image_bytes.startswith(b"RAW_AUDIO_FLOATS:"):
            samples_bytes = image_bytes[len(b"RAW_AUDIO_FLOATS:"):]
            samples = np.frombuffer(samples_bytes, dtype=np.float32)
            n_samples = len(samples)
            c_float_array = (ctypes.c_float * n_samples)(*samples)
            if not hasattr(self, '_audio_sample_buffers'):
                self._audio_sample_buffers = []
            self._audio_sample_buffers.append(c_float_array)
            with suppress_stdout_stderr(disable=self.verbose):
                bitmap = self._mtmd_cpp.mtmd_bitmap_init_from_audio(
                    n_samples,
                    c_float_array
                )
            if bitmap is None:
                raise ValueError("Failed to create audio bitmap from samples")
            return bitmap
        return super()._create_bitmap_from_bytes(image_bytes)

def resample_audio(samples: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    if orig_sr == target_sr:
        return samples
    duration = len(samples) / orig_sr
    n_target_samples = int(duration * target_sr)
    orig_indices = np.linspace(0, len(samples) - 1, len(samples))
    target_indices = np.linspace(0, len(samples) - 1, n_target_samples)
    return np.interp(target_indices, orig_indices, samples).astype(np.float32)

def load_wav_samples_16k(wav_path: str) -> np.ndarray:
    import wave
    with wave.open(wav_path, "rb") as w:
        n_channels = w.getnchannels()
        sampwidth = w.getsampwidth()
        framerate = w.getframerate()
        n_frames = w.getnframes()
        data = w.readframes(n_frames)
        
        if sampwidth == 1:
            samples = np.frombuffer(data, dtype=np.uint8).astype(np.float32) - 128
            samples = samples / 128.0
        elif sampwidth == 2:
            samples = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
        elif sampwidth == 4:
            samples = np.frombuffer(data, dtype=np.int32).astype(np.float32) / 2147483648.0
        else:
            raise ValueError(f"Unsupported WAV sample width: {sampwidth}")
            
        if n_channels > 1:
            samples = samples.reshape(-1, n_channels).mean(axis=1)
            
        if framerate != 16000:
            samples = resample_audio(samples, framerate, 16000)
            
        return samples

def extract_video_frames(video_path: str, num_frames: int = None, max_dim: int = None, with_timestamps: bool = False) -> list:
    import cv2
    import base64
    if num_frames is None:
        num_frames = CONFIG_VIDEO_FRAMES
    if max_dim is None:
        max_dim = CONFIG_FRAME_MAX_DIM

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"Could not open video: {video_path}")
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    if total_frames <= 0:
        raise ValueError(f"Invalid frame count for video: {video_path}")

    target_count = min(max(num_frames, 4), total_frames)
    indices = np.linspace(0, total_frames - 1, target_count, dtype=int)
    frames_base64 = []

    for idx in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ret, frame = cap.read()
        if not ret or frame is None:
            continue

        h, w = frame.shape[:2]
        if max(h, w) > max_dim:
            scale = max_dim / float(max(h, w))
            new_w, new_h = int(w * scale), int(h * scale)
            frame = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)

        ret, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        if not ret:
            continue
        b64_str = base64.b64encode(buffer).decode("utf-8")
        url = f"data:image/jpeg;base64,{b64_str}"
        frames_base64.append((url, float(idx) / fps if fps > 0 else None) if with_timestamps else url)

    cap.release()
    return frames_base64

def load_media_content(file_path: str, multimodal_enabled: bool = True):
    """
    Loads media content (text, image, audio, or video) from file_path.
    Logs loading progress to CLI and returns structured content payloads.
    """
    import base64
    ext = os.path.splitext(file_path)[1].lower()
    base_name = os.path.basename(file_path)
    
    # 1. Text/Python files
    if ext in (".py", ".txt", ".md", ".csv", ".json", ".html"):
        try:
            with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read()
            print(f"{COLOR_GREEN}[Loaded File Context: {file_path}]{COLOR_RESET}")
            return {"type": "text", "text": f"--- Content of file '{base_name}': ---\n{content}\n--- End of file ---"}
        except Exception as e:
            return {"type": "text", "text": f"Error reading text file {file_path}: {e}"}
            
    if not multimodal_enabled:
        return None

    # 2. Images
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        try:
            import io
            from PIL import Image
            with Image.open(file_path) as img:
                w, h = img.size
                max_dim = 1280
                if max(w, h) > max_dim:
                    scale = max_dim / float(max(w, h))
                    new_w, new_h = max(1, int(w * scale)), max(1, int(h * scale))
                    img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                img_format = "JPEG" if ext in (".jpg", ".jpeg") else "PNG"
                mime_type = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
                img.convert("RGB").save(buf, format=img_format, quality=90)
                b64_data = base64.b64encode(buf.getvalue()).decode("utf-8")
            data_url = f"data:{mime_type};base64,{b64_data}"
            print(f"{COLOR_GREEN}[Loaded Image: {file_path}]{COLOR_RESET}")
            return {"type": "image_url", "image_url": {"url": data_url}}
        except Exception as e:
            return {"type": "text", "text": f"Error loading image file {file_path}: {e}"}
        
    # 3. Audio
    elif ext in (".wav", ".mp3", ".flac", ".ogg"):
        try:
            target_path = file_path
            temp_wav = None
            if ext != ".wav":
                import tempfile
                temp_wav = tempfile.mktemp(suffix=".wav")
                cmd = ["ffmpeg", "-y", "-i", file_path, "-ar", "16000", "-ac", "1", temp_wav]
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                target_path = temp_wav
            
            samples = load_wav_samples_16k(target_path)
            if temp_wav and os.path.exists(temp_wav):
                os.remove(temp_wav)
                
            samples_bytes = samples.astype(np.float32).tobytes()
            packed_bytes = b"RAW_AUDIO_FLOATS:" + samples_bytes
            b64_str = base64.b64encode(packed_bytes).decode("utf-8")
            audio_url = f"data:audio/wav;base64,{b64_str}"
            print(f"{COLOR_GREEN}[Loaded Audio: {file_path} ({len(samples)} samples @ 16kHz)]{COLOR_RESET}")
            return {"type": "image_url", "image_url": {"url": audio_url}}
        except Exception as e:
            return {"type": "text", "text": f"Error loading audio file {file_path}: {e}"}
            
    # 4. Video
    elif ext in (".mp4", ".avi", ".mkv", ".mov", ".webm"):
        try:
            print(f"{COLOR_CYAN}[Extracting frames from video: {file_path} (sampling {CONFIG_VIDEO_FRAMES} frames)...]{COLOR_RESET}")
            frames = extract_video_frames(file_path, num_frames=CONFIG_VIDEO_FRAMES, with_timestamps=True)
            print(f"{COLOR_GREEN}[Loaded Video: {file_path} (extracted {len(frames)} frames)]{COLOR_RESET}")
            content = []
            for index, (url, timestamp) in enumerate(frames, 1):
                at = f" at {timestamp:.2f}s" if timestamp is not None else ""
                content.append({"type": "text", "text": f"Video frame {index}/{len(frames)}{at}, in chronological order:"})
                content.append({"type": "image_url", "image_url": {"url": url}})
            return content
        except Exception as e:
            return {"type": "text", "text": f"Error loading video file {file_path}: {e}"}
            
    return None
