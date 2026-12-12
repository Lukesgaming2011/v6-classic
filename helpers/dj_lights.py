"""Timed light pulses driven by bass onsets from Windows playback."""
import asyncio
import re
from functools import partial
from queue import Empty, Full, Queue
from time import monotonic


MIN_PULSE_INTERVAL = 0.48
PULSE_WIDTH = 0.18
MAX_DURATION = 600


def parse_command(text):
    text = re.sub(r'^(?:(?:(?:can|could|would) (?:you|u)|please)\s+)+', '', text.strip(), flags=re.I)
    text = text.rstrip(' .!?')
    if re.fullmatch(r'(?:stop|end|disable|turn off) (?:the )?dj mode', text, re.I):
        return {'action': 'dj_stop'}
    if re.fullmatch(r'(?:check |show )?dj mode status', text, re.I):
        return {'action': 'dj_status'}
    mode = re.fullmatch(r'(?:(?:start|enable|turn on) (?:the )?)?(?:beat[- ]sync(?:ed)? )?dj mode(.*)', text, re.I)
    if not mode:
        return None
    tail = mode[1].strip()
    sync = 'beat'
    modifier = r'(?:without beat sync|with beat sync|sync(?:ed)? (?:to|with) (?:(?:the|my) )?(?:music beats|music|beats?))'
    for pattern in (rf'^({modifier})(?:\s+|$)', rf'(?:^|\s+)({modifier})$'):
        match = re.search(pattern, tail, re.I)
        if match:
            sync = 'fixed' if match[1].lower().startswith('without') else 'beat'
            tail = (tail[:match.start()] + tail[match.end():]).strip()
            break
    args = {'action': 'dj_start', 'target': 'all', 'sync': sync}
    timing = r'for\s+(\d{1,6})\s*(seconds?|secs?|s|minutes?|mins?|m)\b'
    if not tail:
        return args
    match = re.fullmatch(rf'{timing}(?:\s+on\s+([^";]+))?', tail, re.I)
    if match:
        quantity, unit, target = match.groups()
    else:
        match = re.fullmatch(rf'on\s+([^";]+?)\s+{timing}', tail, re.I)
        if not match:
            return None
        target, quantity, unit = match.groups()
    if target:
        args['target'] = target.strip("'\" ")
    args['duration_seconds'] = int(quantity) * (60 if unit.lower().startswith('m') else 1)
    return args


class BassOnset:
    """Detect a bass-energy rise relative to the recent signal, with a silence floor."""

    def __init__(self, rate, frames, channels):
        import numpy as np

        self.np = np
        self.channels = channels
        self.frames = frames
        self.window = np.hanning(frames)
        frequencies = np.fft.rfftfreq(frames, 1 / rate)
        self.bass_bins = (frequencies >= 40) & (frequencies <= 180)
        self.average = 0.0
        self.previous = 0.0
        self.last_beat = float('-inf')

    def feed(self, pcm, now):
        np = self.np
        samples = np.frombuffer(pcm, dtype='<i2')
        if len(samples) != self.frames * self.channels:
            return False
        samples = samples.reshape(self.frames, self.channels) * (1 / 32768)
        spectrum = np.fft.rfft(samples * self.window[:, None], axis=0)
        power = float(np.mean(np.sum(abs(spectrum[self.bass_bins]) ** 2, axis=0))) / self.frames ** 2
        beat = (power > max(0.00005, self.average * 2.5, self.previous * 1.55)
                and now - self.last_beat >= MIN_PULSE_INTERVAL)
        self.average += 0.07 * (power - self.average)
        self.previous = power
        if beat:
            self.last_beat = now
        return beat


class PlaybackBeats:
    """Keep at most one pending beat and hold no recorded audio."""

    def __init__(self):
        self.beats = Queue(maxsize=1)

    def __enter__(self):
        try:
            import pyaudiowpatch as audio
        except ImportError:
            raise ValueError('Install PyAudioWPatch and NumPy in the V6 Python environment for beat sync.') from None
        try:
            self.audio = audio.PyAudio()
        except OSError:
            raise ValueError('Windows audio capture could not start.') from None
        try:
            device = self.audio.get_default_wasapi_loopback()
            rate, channels = int(device['defaultSampleRate']), device['maxInputChannels']
            frames = 2048
            self.detector = BassOnset(rate, frames, channels)
            self.stream = self.audio.open(format=audio.paInt16, channels=channels, rate=rate, input=True,
                                          input_device_index=device['index'], frames_per_buffer=frames,
                                          stream_callback=partial(self._callback, audio.paContinue))
        except ImportError:
            self.audio.terminate()
            raise ValueError('Install NumPy in the V6 Python environment for beat sync.') from None
        except (LookupError, OSError, ValueError):
            self.audio.terminate()
            raise ValueError('Could not open the default Windows playback device for beat sync.') from None
        except Exception:
            self.audio.terminate()
            raise
        return self

    def _callback(self, keep_going, pcm, frame_count, time_info, status):
        now = monotonic()
        if self.detector.feed(pcm, now):
            try:
                self.beats.put_nowait(now)
            except Full:
                try:
                    self.beats.get_nowait()
                except Empty:
                    pass
                self.beats.put_nowait(now)
        return None, keep_going

    def pop(self):
        try:
            return monotonic() - self.beats.get_nowait() < 0.25
        except Empty:
            return False

    def __exit__(self, *exc):
        try:
            self.stream.close()
        finally:
            self.audio.terminate()


async def pulse_lights(duration, stop, set_level, beat_ready=None):
    """Send current pulses only. Never accumulate lighting commands behind the network."""
    deadline = monotonic() + duration
    next_pulse = monotonic()
    while not stop.is_set() and monotonic() < deadline:
        now = monotonic()
        if now >= next_pulse and (beat_ready is None or beat_ready()):
            next_pulse = now + MIN_PULSE_INTERVAL
            await set_level(100)
            await wait_for_stop(stop, min(PULSE_WIDTH, deadline - monotonic()))
            if not stop.is_set() and monotonic() < deadline:
                await set_level(0)
        else:
            await wait_for_stop(stop, min(0.025, deadline - now))


async def wait_for_stop(stop, seconds):
    if seconds > 0:
        try:
            await asyncio.wait_for(stop.wait(), seconds)
        except TimeoutError:
            pass
