# Local voice input and output

Spoken replies use cached Kokoro-82M with the `af_bella` voice. Speech input uses
cached OpenAI Whisper `small`, English. Both run on CPU to leave GPU memory for
Gemma and training. Runtime model loading uses local files only; it does not
download weights or send speech to a service. Missing assets produce an error;
spoken output can fall back to the installed Windows speech synthesizer.

Set `voice.tts_enabled` to `true` in your local `config.json` to enable spoken
replies on startup. Use the V6 runtime environment from the README.

```powershell
python "Gemma 4 multimodel.py"
```

Commands inside V6:

| Command | Action |
|---|---|
| `/tts` or `/voice` | Toggle spoken replies |
| `/mic` or `/speak` | Record and transcribe one microphone turn |
| `/listen` | Toggle hands-free, alternating listening and spoken replies |
| `/voice status` | Show local engines, selected voice, dependencies and last error |

Microphone capture stops after 1.6 seconds of silence following speech, after
6 seconds without speech, when Enter is pressed, or at the 30-second recording
limit. Silence does not invoke Whisper. Captured microphone audio stays in memory;
it is not written to a WAV file. The recognizer is cached between turns. Device
failures return control to chat. Configuration options in `voice` include
`input_device` (PortAudio index or matching name), `speech_threshold`,
`silence_seconds`, `max_record_seconds`, `language`, `whisper_model`, and `whisper_cache`.
Output uses the Windows default playback device.

The current default input is the HyperX QuadCast microphone. The current default
output is the Odyssey G5 audio device. Change Windows' default playback device
if that is not where you want to hear speech.

To verify voice independently of Gemma:

```powershell
python scripts/check_local_voice.py
python scripts/check_local_voice.py --play
python scripts/check_local_voice.py --mic
```

The check blocks network sockets, synthesizes a local WAV, transcribes it, compares
words, and checks microphone device settings. It records microphone audio only
with `--mic`. The first restored check in `logs/local-voice/restored-20261031/`
passed with zero word errors on the generated 5.55-second sample. This verifies
the local audio/model path; it does not measure real microphone accuracy in noise.

Cached assets used here: Kokoro's `config.json`, `kokoro-v1_0.pth`, and
`voices/af_bella.pt` in the Hugging Face cache; the installed `en_core_web_sm`
phonemizer package; and `~/.cache/whisper/small.pt`. A fresh computer must install
the optional voice packages and obtain these assets before running offline.
