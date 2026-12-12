# V6 Beta desktop UI

Double-click **Start V6 Beta.bat** in the V6 folder. It opens a separate native
Windows WebView2 window with a dark, Codex-inspired interface. The CLI remains
available through its original entry point. The beta does not replace the model
or activate a training adapter.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements/beta.txt
.\.venv\Scripts\python.exe scripts/beta_ui.py --desktop
```

For a browser window instead:

```powershell
.\.venv\Scripts\python.exe scripts/beta_ui.py
```

The launcher chooses an available loopback port starting at 18866. `--port 18866`
sets a specific port; `--no-open` runs only the local UI server. The desktop window
requires Microsoft Edge WebView2 Runtime. The double-click launcher uses
`.venv\Scripts\python.exe` when present and falls back to `py -3.12`.

## Chat and streaming

- New chats, search, rename and delete controls live in the left sidebar.
- **Temporary chat**, directly under New chat, starts a session-only conversation.
  Its transcript is held in RAM and stays out of saved chat history. It is not
  restored on reload/restart. Long-term memory retrieval/archiving and host tools
  are disabled for temporary turns. Attachments and generated speech use an owned
  temporary scratch folder that is removed when the beta service closes normally.
  Temporary chats do not write to `data/beta/chats.sqlite3`.
- Saved chats use V6's existing agent loop and tools automatically. Its checks
  can delay display until a reply is verified; no artificial typing effect is
  used to imitate model streaming. Internal thought/tool channels are filtered
  even when a marker is split across network chunks.
- Desktop actions also require observed results before completion claims.
  YouTube playback selects matching visible titles and checks the player; see
  [Desktop control](desktop-control.md).
- Enter sends; Shift+Enter inserts a new line. Ctrl+N starts a new chat; Ctrl+K
  searches. Stop interrupts the reply and requests cancellation of media jobs or
  transfers started by that task. The task trace shows when active work has
  ended. [Workspace tools](workspace-tools.md) describes the cancellation boundaries.
- Code blocks have copy buttons. The beta formats a small safe Markdown subset;
  model-provided HTML/scripts are never executed.

The model starts when you connect or send the first message. It may take a little
time to load. A running weight-training job keeps its GPU session; the beta reports
that it is busy rather than loading a competing model. The API credentials stay
in the Python service. It binds only to loopback and retains API bearer auth.

To reuse an existing local V6 API instead of starting another:

```powershell
$env:V6_BETA_API_URL = 'http://127.0.0.1:8000'
# Use that server's existing V6_API_TOKEN in the environment.
python scripts/beta_ui.py --desktop
```

The optional `V6_API_MTP_PORT` API setting isolates a beta-managed MTP server from
other V6 processes. The beta chooses it automatically. Closing the desktop window
stops its owned API/model processes; an externally connected API is left running.

## Hubspace DJ mode

In a saved chat with full tool access and Lights enabled, try:

- **DJ mode for 30 seconds** to pulse from full brightness to off on bass beats from the default Windows playback device.
- **DJ mode for 2 minutes on Bedroom** to limit the effect to a device or room.
- **DJ mode without beat sync for 15 seconds** for steady pulses.
- **DJ mode status** or **stop DJ mode** to check or end the session.

Choose a duration from 1 second to 10 minutes. V6 uses Windows playback
audio in memory and sends light changes through Hubspace. Slow requests can
skip beats. At the end, V6 sends each light its previous power and brightness
settings. Install the Lights dependencies from **Settings → Agent tools** if
beat sync reports a missing package.

## Attachments

Use **+**, drag and drop, or paste an image into the composer. Each message accepts
up to eight attachments, 128 MB each. Previews remain in saved conversations.

| Input | What the model receives |
|---|---|
| PNG, JPEG, WebP, BMP | An image resized to fit within 1280 × 1280 |
| MP4, MOV, MKV, WebM, AVI | Up to six timestamped frames across the video |
| WAV, MP3, M4A, FLAC, Ogg, AAC, Opus | Up to the first 60 seconds of audio |
| Text and code files | Up to 40,000 characters |

Video audio is not included; attach a separate audio file to discuss its sound.
Video playback depends on the browser's installed codecs; a sampled poster and
download link remain available. Video frame sampling is not continuous viewing.
FFmpeg is required for audio decoding; OpenCV is required for video sampling.

The most recent media turn stays in model context for follow-up questions. Older
attachments remain in the chat but are represented by filenames; reattach them
to inspect them again. V6's context limits still apply.

## Voice

The compact **Now playing** row shows your active music or browser media. Expand
it for controls and playback details. See [Now playing](media-player.md).

**Live** requests microphone permission and then alternates between listening,
local transcription, a streamed response, and local speech. It pauses recording
while speaking. **End** or Escape stops live mode. This is alternating voice chat,
not simultaneous speech interruption/full-duplex audio.

The small microphone button dictates into the composer without sending. Click
it again to finish recording. The speaker button enables spoken replies for typed
messages. Individual replies can also be read aloud.

Recognition uses cached Whisper small on CPU. Speech uses cached Kokoro Bella on
CPU. There is no browser cloud speech recognition or hosted voice API. Browser
audio is decoded locally with FFmpeg and transient capture files are removed after
transcription. Generated voice WAVs remain local. See [Local voice](local-voice.md)
for the existing offline model assets.

## Workspace appearance and interaction

The workspace uses a charcoal and sage theme, grouped chat history, a responsive
sidebar, and a composer that stays at the bottom. Settings include Roomy and
Compact message spacing; spacing and sidebar preferences survive reloads.
The composer shows built-in V6 tools or temporary-chat mode. Saved chats always
use the V6 agent and its registered tools; there is no tools toggle. The existing
read, observe, act, and verify checks remain in that shared agent runtime.
Temporary chats retain their conversation-only isolation.

Click the model name in the composer to open model settings. Installed language
models in `models/`, `Gemma 4 Mini/`, and the project root appear automatically;
projectors and MTP draft files are excluded. Expand **Add a local GGUF model** to register another
existing model by its full local path, then select it and click **Use model**.
Model files are not downloaded or copied by registration.

Selection is saved in `data/beta/models.json`. Switching releases V6's owned
inference process; the next message loads the chosen model. Active replies block
model switching. Existing externally connected APIs manage their own selection.
The installed MTP drafter/projector is used only with the default 12B model.
Other models use their embedded chat template and currently accept text input;
media chats require selecting the default 12B model. A compatible GGUF and support
in the installed llama.cpp runtime are required; registration does not certify
the model's quality or tool-calling reliability.

Unsent text is saved per normal chat in this browser's local storage and restored
when switching chats or reloading. Temporary-chat drafts are never persisted.
Attachments are not part of saved drafts. While a reply streams, you can type the
next draft; Enter keeps it in the composer. Use the Stop reply button to stop.
Scrolling up pauses automatic scrolling; Back to latest resumes it.

The latest failed or interrupted reply offers Try again. This retains the old
reply and retries the same user question without adding another user message.
In an agent chat, Retry checks earlier verified file receipts for that question
and gives the model current file status so it can continue unfinished work.
Newly typed drafts remain in the composer during a retry. Retry is available
when the running beta backend advertises support for it.

The disposable `scripts/preview_beta_ui.py` fixture serves synthetic replies on
localhost without loading the model or enabling host actions. Its data is under
`logs/ui-polish/preview-data`, separate from saved V6 chats. Current UI checks
cover draft restoration and temporary isolation, streaming and duplicate-send
handling, retry, scroll-follow controls, settings, and a 390-pixel mobile layout.

## Storage and beta checks

Chats are stored in `data/beta/chats.sqlite3`, attachments in
`data/beta/attachments`, and generated speech in `data/beta/speech`. These do not
overwrite CLI conversations or the older App/V5 history. Chat deletion removes
its database records; files are retained for beta recovery rather than silently
purged from disk. All styles, icons, and scripts are bundled locally.

```powershell
python -m unittest discover -s tests -p test_beta_ui.py -v
python -m unittest discover -s tests -p test_chat_stream.py -v
```

Automated checks exercise actual SSE proxying, persistence, media preparation,
session/origin checks, safe text downloads, local voice routing, and internal-channel
filtering. Browser checks exercised streaming, rounded messages, code formatting,
renaming/reloading, and image/video/audio uploads against a clearly labelled local
model fixture. Real voice routes were also exercised with a generated sample.
The native desktop window and microphone permission prompt were verified. After
the earlier training job finished, a real V6 session successfully returned a
greeting and described a combined image, sampled-video, and audio message. These
checks verify the input path, not the factual accuracy of every model description.
A full live microphone → real V6 reply → playback conversation remains a manual
beta acceptance check; the local transcription and speech routes were checked
separately with generated audio.
# Workspace additions

The [Settings redesign and download awareness](settings-and-download-awareness.md)
add separate settings sections, persistent Light/Dark/Black themes, and recent
download metadata for follow-up questions in saved chats.

Settings also includes a [conversation context slider](context-settings.md)
with per-model limits and estimated VRAM, and a configurable video download
folder that defaults to Windows Downloads.

Task progress, bounded desktop recovery, cooperative Stop task, personal memory editing with Undo, model profiles, and the Ctrl+Shift+P command palette are documented in [workspace-tools.md](workspace-tools.md).

