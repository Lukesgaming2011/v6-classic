# Now playing

V6 shows a compact Now playing section in the left Workspace sidebar. It reads the actual
Windows media sessions from Supersonic and browsers such as Chrome or Edge.
It does not require adding files and does not create a playback queue.

Expand the section to see the current title, artist, source, position, and controls inside the sidebar.
When the player supplies artwork through Windows, the expanded panel also shows
album cover art or the video's media thumbnail. This is a still preview supplied
by the source, rather than a second playing video. Artwork changes with the
selected source and track; missing images are hidden. Bounded raster thumbnails
are read locally, with no remote image URLs fetched by V6.
Automatic source prioritizes an actively playing session and the current Windows
session. The source dropdown can pin a particular player. Available controls are
limited to what that player exposes to Windows. Actions target the selected
session; a closed or changed session is rejected rather than using global keys.

Routine Supersonic confirmations, including the favorites/shuffle message, are
collapsed under Music in the conversation. Their original text is retained and
can be expanded. The expanded player has compact artwork, a seek bar, transport controls and a source dropdown. The Playback details disclosure has been removed.
These receipts describe requests; the live row separately reports observed state.
Supersonic remains the normal music playback route.

Native media reads run in the existing isolated worker, with bounded requests
and cached status. Browser integration depends on the browser exposing a Windows
media session. If no active session exists, the row says Nothing playing. A
browser session is labelled Media when Windows does not identify its media type.

The earlier file-library UI has been retired. Existing local records/files are
left intact for compatibility; nothing was deleted by this UI change.

## Video download button

The expanded sidebar media menu includes a small Download video button for
browser sessions. V6 passively reads the matching browser document and its
address. The button activates only when that document's title matches the
Windows media session and identifies one exact YouTube video URL. Other sites,
ambiguous matches, and unavailable browser addresses leave it disabled. V6 does
not search for a similar title or change the browser's playback.

Clicking the button rechecks the source, then downloads a single MP4 with the
installed yt-dlp and FFmpeg into the Windows Downloads folder by default.
Settings → Downloads lets you enter a different absolute folder path, save it,
or reset it with Use Downloads. The destination is saved in V6's
`data/beta/download-settings.json`; Music ripper's own configuration is unchanged.
V6 still uses Music ripper's `nexus_v2.db` catalog. A small
progress label reports download, merge/verification, completion, or errors.
No download starts merely from opening the menu. One download runs at a time;
duplicate requests reuse the current job or an existing local video.

The final path must be the downloader's exact output inside the selected folder and must
pass FFprobe video verification before catalog registration. V6 never selects
the newest unrelated file. Existing audio rows in `local_vault` are preserved;
video records also live in the additive `v6_video_downloads` table. For an ID
without an audio row, the video appears in Music ripper's ordinary catalog too.
Refresh Music ripper's local vault to see new entries.

Job status is saved locally under V6's beta data directory. Closing V6 interrupts
an unfinished job; restart reports it as interrupted. yt-dlp may leave resumable
partial files. No browser cookies, account credentials, or sign-in bypass are
used, so sources requiring authentication may return an error.

Validation: 44 relevant tests passed, covering URL/title matching, authentication,
stale-session rejection, exact output verification, duplicate jobs, interrupted
jobs, and preservation of existing audio records, plus media/UI regressions.
The download pipeline tests used temporary fixture files and a fake downloader;
no real online video was downloaded during validation. The live UI recognized
the currently playing YouTube video and enabled its button without starting it.

Each new job captures its destination when it starts. Changing the setting does
not redirect a running job or move existing files. Duplicate detection respects
the selected destination, so an older copy elsewhere does not prevent saving to
a newly chosen folder. Missing directories are created when downloading.


## Background transcoding

Movie, TV episode and general FFmpeg conversions now return a queued job immediately.
The shared queue lives in `data/media-jobs/jobs.sqlite3`; a detached Python worker runs
one job at a time. Closing a chat or restarting V6 does not cancel the worker. Stop
in the media panel cancels the active job; verified completed files remain.
After a machine reboot or worker failure, unfinished jobs report interrupted, rather
than silently restarting an encode. Ask V6 to retry the original request.

The collapsed media card shows overall file-weighted progress. Expand it for the
current filename, completed/total files, phase, progress, and HandBrake's reported
per-file ETA and frame rate when available. Scanning and queued jobs can be
indeterminate. Playback continues to use its own controls below the encoding card.
V6 receives observed active-job metadata with saved-chat requests.

`transcode_movie` and `transcode_tv_show` accept start, plan, status, list and cancel
(job_id), with commit=false for a read-only plan. Movie batches select the largest
video in each immediate movie folder; include_extras=true includes all tracks.
TV batches map alphabetically sorted video files to SxxExx names. Supply the source,
destination, show/season and exact preset in chat. DVD, Blue-ray and Blue-ray basic
use a snapshot of the installed HandBrake custom preset; hardware errors are surfaced
without silently changing the encoder or quality. Other HandBrake preset names are
accepted and validated by the encoder.

`convert_media` uses the same queue for MP4, MKV, MOV, AVI, WebM, MP3, WAV, FLAC,
OGG, M4A and AAC. Stereo SBS, top/bottom and anaglyph require separate eye streams.
These are local-file conversions; disc decryption and universal codec support are
not implied. Stereo filters and each supported output container have not all been
verified on real user media.

Outputs encode to unique partial files beside the destination. FFprobe checks the
expected stream and duration before atomic publication without overwrite. An existing
output is skipped only if it passes the same checks; an invalid existing file fails
the job and stays untouched. Cancelled/failed partial files owned by the worker are
removed. Source files are never deleted. Completed means all files verified, not
merely that HandBrake/FFmpeg returned zero.

Validation on 2026-11-08: real short synthetic videos encoded with FFmpeg, built-in
HandBrake Fast 1080p30 and the installed Blue-ray basic NVENC preset. Tests cover
queue serialization, duplicate targets, process isolation, cancellation, invalid
presets, existing valid/invalid files and source/output validation. UI progress uses
an explicitly labelled synthetic fixture. No real movie batch was started.
