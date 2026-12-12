# Conversation, playback context, and broad questions

Ordinary replies no longer create a task progress disclosure. The panel appears
only when runtime telemetry contains tool activity, desktop recovery, or an
action still executing. Polling continues invisibly until activity is observed,
so a later tool call still displays progress. This also hides old generic
started/checks-passed/finished cards when saved chats are reopened.

Supersonic playback-request receipts use “Now playing music” once an actual
playing Supersonic session is observed. Unconfirmed requests retain a neutral
Music requested label. Pause/stop receipts do not falsely announce playback.
The original receipt remains expandable.

Before a saved-chat response starts, V6 reads the same Windows media sessions
as the sidebar and supplies bounded title, artist/channel, album, playback
state, position, and duration metadata. The sidebar's selected source is
preferred, while up to two other sessions provide disambiguating context.
Fresh source matching handles tracks changing between the UI poll and send.
Windows-reported music/video types are preserved; unspecified media is not
guessed. No artwork bytes or raw audio/video are inserted into the prompt.

The model is directed to resolve “this song” and “the video playing” from those
facts, instead of asking for a title already supplied. This provides metadata,
not proof of listening to the audio or viewing the video. Unavailable and empty
media states are explicit. Temporary chats do not receive media context.

Broad product-history requests now keep web_search available instead of
receiving only a phone-control keyword boost. Both agent response paths execute
one initial read-only search through the normal tracked tool runner before
answering a product overview. Results remain untrusted evidence. Guidance asks
for named generations, years, concrete features, scope, and supported sources;
failed searches remain visible as evidence gaps rather than invented results.

Validation: isolated UI checks observed zero progress cards for a no-tool
response, one card for a real fixture tool call, and Now playing music after
observed fixture playback, including reload. Automated tests capture fresh
playback metadata in the proxied model payload and verify temporary isolation,
search routing, actual search execution, and failed-lookup handling.
The final targeted suite passed 98 tests. A real Mini-model metadata smoke test
correctly identified a supplied fixture song and artist; it did not receive raw
audio. Results are in logs/workspace-tools/conversation-media-tests.txt and
playback-context-smoke.txt.

Real Mini-model smoke tests stopped returning only a database disclaimer and
produced named Galaxy S timelines. However, both ungrounded and search-assisted
responses still included inaccurate feature claims. The change addresses the
dead-end behavior and supplies evidence; it does not establish trustworthy
factual accuracy for the small model. The smoke outputs are retained under
logs/workspace-tools/factual-answer-smoke.txt and factual-grounded-smoke.txt.
