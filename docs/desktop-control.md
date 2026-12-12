# Desktop control and YouTube playback

V6's desktop agent shares the action-observation contract across CLI and API.
Desktop tasks require observed controls and post-action evidence. A model-only
claim that it clicked or opened something cannot satisfy a desktop task.

For YouTube playback use `control_desktop` (or `control_browser`) with
`action: play_youtube_video`, `target: Aria Math`, and optionally
`position: bottom right`. The action inspects the current YouTube accessibility
tree, matches an actual visible video title, focuses the browser without clicking
page content, re-inspects, clicks the observed title or Play control, and checks
the player. If the title is absent, it opens a YouTube search for that title.
It never selects random coordinates or a duration/view-count badge.

Verification requires a YouTube watch URL, a matching document title, and the
player's Pause control; an identified advertisement does not count. This proves
the player's reported playing state, not audible sound or speaker volume.
`action: playback_status` reads the same evidence without clicking or navigating.
Missing accessibility evidence produces an unverified result, never a guessed
success. This implementation currently expects English player labels.

Explicit requests such as `play Aria Math on youtube`, `play music i have yt
opened`, and contextual `js open aria math in the bottom right` route directly
through this workflow. Normal chat requests still use the model-driven loop.
Browser search and URL commands request actual navigation instead of merely
focusing any existing browser window. Opening a URL alone is not verified loading.

Generic input routines refuse to type when the requested input field cannot be
found. UI Automation uses literal names and values, stays inside the requested
or foreground window, and reports click failures instead of swallowing them.

Regression coverage is in `tests/test_youtube_desktop.py`, including both API
reply modes. These tests use isolated observations and mock clicks, not a user's
live media session. Live browser accessibility support varies by application;
a real playback acceptance check remains necessary for each browser setup.
