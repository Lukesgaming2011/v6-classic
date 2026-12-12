# Settings and download awareness

Settings uses a two-column dialog with separate Appearance, Models,
Conversation, Downloads, and Voice & files sections. Narrow screens use a
scrolling section bar. Arrow keys, Home, and End navigate the sections.
The model picker and Model settings command open the Models section directly.
Model profiles remain available under a disclosure instead of crowding the
basic model controls.

Appearance offers Light, Dark, and Black themes. The choice is stored in
`data/beta/appearance.json` and rendered on the initial HTML element before
styles load. This persists across desktop restarts, including private webviews,
without depending on browser local storage. Chat, composer, dialogs, controls,
code, and the media panel use the same theme. The original Dark choice is left
selected after validation.

Download awareness is enabled by default in Settings → Downloads. Saved-chat
requests receive a bounded, fresh snapshot of recent V6 download activity.
It contains title, source URL, local path, file-presence check, progress/status,
and activity time. Recent activity normally covers the past day; explicit
video/download references can retrieve older retained jobs. Up to three entries
reach the model, newest first. The snapshot is rebuilt before the latest user
message, rather than repeatedly appended to saved chat history.

This supports references such as “the video I just downloaded” and questions
about its title, location, and state. Metadata does not provide the video's
contents; V6 must inspect or attach the video before describing its actual
scenes or audio. Titles and paths are marked as untrusted data rather than
instructions. Failed, unfinished, interrupted, and missing-file states are
distinguished from successful downloads. Temporary chats receive no download
activity. Turning Download awareness off excludes it from saved-chat requests
as well, without deleting the download catalog or changing the folder setting.

Downloads also lists recent activity so the user can review the metadata V6
uses. Existing Download folder, Use Downloads, model/context settings, and
voice preferences retain their behavior.

Validation: 94 targeted tests passed. Added tests capture the actual proxied
model request to confirm context injection, missing-file handling, no repeated
snapshot accumulation, temporary-chat isolation, disabled awareness, and
authenticated theme persistence in initial HTML. Browser checks covered all
three themes, reload persistence, keyboard section navigation, context/model
controls, and 390px layout without content overflow. No live model inference or
automatic video-content inspection was needed for these checks.
