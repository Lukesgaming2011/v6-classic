# Media and chat learning update

Chat text selection is enabled in the pywebview desktop window. Mouse dragging and Ctrl+C were checked by pasting copied reply text back into the composer, then clearing the unsent draft.

Saved-chat learning retrieves relevant user-stated preferences and corrections from saved chat records. Settings → Learning can disable it. Temporary chats and assistant replies are excluded. Recognizable credentials are filtered. Notes retain chat provenance; deleting a chat removes its statements from recall. This is retrieval, not model-weight training. Idle sandbox practice remains separately gated by paired validation.

The expanded media menu checks the current song against the NAS folder configured in paths.nas_music_dir. A checkmark means a matching tagged file was found and still exists. Checking, unavailable and no confirmed match have separate states. Scanning runs in the background with a cached file list.

Phone · Symfonium uses the official Android broadcast API through one already-authorized USB or wireless ADB device. Controls are scoped to Symfonium, and playback status is read back before a change is called verified. The AI's media_menu tool can also start a named song/album/artist/playlist and request seeking or volume. Selected phone playback metadata is included in saved-chat context. No phone was connected during implementation, so physical phone playback remains untested. This does not synchronize Navidrome queues or favorites.

Reference: https://docs.symfonium.app/wiki/other/symfonium-api-allow-control-from-other-apps-like-tasker/

Spotify downloads use observed title/artist/duration to select an unambiguous YouTube audio match, save MP3 and metadata through Music ripper, then verify audio and duration with FFprobe. They do not export Spotify's encrypted audio. Covers, conflicting versions and ambiguous matches are refused. Metadata lookup and processing display a spinning download icon. Synthetic audio was used for tests; no online track was downloaded.

The AI and sidebar share download/job controls through the authenticated loopback service. media_menu exposes desktop and phone playback, NAS lookup, source recognition, download progress, destination settings and transcode progress/cancellation. Status operations do not start playback.

Reusable sandbox_tools are JavaScript functions executed inside the existing WASM learning sandbox. At least three distinct real test inputs must pass before a revision is saved. Failed revisions retain the prior working tool. Manifests live outside the model-writable sandbox and are checked against their tested digest. Passing supplied tests is not universal correctness.

adjust_image creates a separate darker PNG, preserves alpha/dimensions, verifies the saved pixels and returns a private visible chat attachment. Follow-up edits use the most recent output attachment. It adjusts brightness; it does not synthesize a new scene.

Validation: tests/test_media_learning_additions.py plus beta UI, video downloads, now playing, learning sandbox, idle learning, answer guidance and player regressions. Full results: logs/media-learning-additions-tests.txt.

## Symfonium follow-up

Phone detection now runs without manually selecting the source. Samsung's named states such as PLAYING(3) are parsed. The same-account Navidrome getNowPlaying feed can show a reported Symfonium song without ADB, explicitly labelled as metadata only, with playback buttons disabled. Spotify web sessions are identified from a matching document and the observed open.spotify.com origin; the browser's SMTC ID remains unchanged for controls.

Connected Symfonium playback now includes a timeline and album artwork. Duration and cover are matched by title, artist and album against the existing Navidrome catalog. Cover requests are authenticated server-side, bounded, validated raster images; credentials are not sent to the browser. Playing position advances from Android's playback-state timestamp and boot uptime. Seek is enabled only when Android advertises the seek action and a duration is known.

Scrubbing preserves the user's drag position while a command is pending, sends a track identity guard, and verifies the new position on the same phone track. The installed Symfonium version treated an absolute seek of 79 as roughly 79 percent, despite current API documentation describing seconds. V6 therefore uses the documented seek_relative command with a seconds delta from a freshly read position and checks the absolute result. A live UI test on paused Grenade moved from about 1:28 to 1:50 and back; album artwork and the 3:42 duration were observed. Pause/resume were also checked through the V6 controls earlier in this follow-up. No phone connection setup or permission changes were automated.

AI media-tool responses include artwork availability rather than embedding large base64 cover data in model context. Validation: logs/symfonium-scrub-artwork-tests.txt and logs/symfonium-focused-tests.txt.
