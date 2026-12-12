# Idle practice in the desktop UI

This document describes the earlier bounded implementation. The current
continuous sandbox implementation supersedes its budget and tool restrictions:
see [Continuous sandbox learning](sandbox-learning.md).

Settings → Learning enables bounded practice while V6 is open, the computer is
awake, and the selected model is already connected and ready. It is off by
default. It does not wake Windows, load another model, download weights, inspect
personal chats/attachments, execute generated code, or change model weights.

Choose an idle delay (1–60 minutes), one answer or up to two recursive review
rounds, and 1–12 sessions per UTC day (default three). Each session is bounded
by 10 minutes between requests, 64 inference requests, 384 output tokens per
request, and a 60-second per-request timeout. An in-flight request may extend
the session past the ten-minute admission budget. There is a ten-minute cooldown.

The controller checks Windows input inactivity as well as V6 interaction.
Chat submission and model/context switches explicitly preempt practice. A
streaming request uses an authenticated task ID; cancellation is checked before
generation and between model chunks. This is cooperative preemption, not an
instant GPU-kernel interrupt. Background encodes, foreground tools and existing
weight training block a practice session. Closing V6 cancels idle practice.

A session creates four worked training problems from known procedural families.
It answers, checks training answers, and reviews failures within the chosen
depth. The model drafts one reusable lesson from training examples only. Eight
fresh prompt-disjoint validation cases compare baseline and candidate context,
using the same model, seed, answer/review budget and strict JSON checker.
Condition order alternates. Validation answers never enter lesson generation.

A lesson enters normal persistent experience retrieval only if validation has
at least two paired wins, zero paired regressions, zero request errors and all
eight complete pairs. This is a small within-family gate, not proof of broad
improvement or general intelligence. No independent transfer benchmark is run
by the idle controller. Settings shows actual paired scores; failed or paused
cycles cannot claim a learned lesson. Undo latest lesson excludes that lesson
from subsequent retrieval without deleting its audit record. Existing sessions
may already have consumed the context before Undo.

Settings and bounded recent summaries live in `data/beta/idle-learning/`.
Per-session JSON records retain the candidate and evaluation evidence. Promoted
lessons use the existing `data/experience.sqlite3` store. Default-off prevents
unrequested background GPU use when upgrading an existing installation.

Validation uses isolated synthetic model fixtures for scheduler, recursive
review, paired gates, promotion, rollback, request budgets, ephemeral inference
and authenticated settings routes. These tests establish plumbing, not a
measured improvement by the installed 12B model. No live lesson has been promoted
as part of this implementation.

## Larger text attachments

Text/code attachments no longer have the old 40,000-character cap. They use the
existing 128 MiB per-file upload bound, with a bounded read and no silent text
truncation. The complete file is saved and forwarded. Large attachment notes
explicitly remind users that the selected model's context budget still applies.
Acceptance of a file does not mean its entire contents fit in one model request.

An integration test uploads a UTF-8 document over 200,000 characters, checks the
ending reaches the upstream request intact, and verifies byte-identical download.
Oversized-file rejection also checks that temporary upload files are cleaned up.

## Context estimate correction

The model maximum is a GGUF architecture limit, not a tested GPU capacity.
The VRAM estimate includes main-model, projector and draft weights, F16 main and
MTP draft caches, sliding-cache microbatch padding and a 2 GiB runtime allowance.
The working budget reserves the greater of 2 GiB or 15% of GPU capacity for
headroom. Neither number is a measured peak or a promise of fitting.

The installed 12B GGUF has 40 local 1,024-token-window layers and eight global
attention layers. That hybrid layout makes its cache smaller than an all-global
model, but the former estimate omitted the draft cache and used a 1 GiB flat
allowance. At 262,144 tokens the corrected heuristic is about 14.6 GiB, above
the 13.54 GiB working budget on the detected 15.93 GiB GPU. The default
recommendation remains 16,384. The user's saved selection is preserved. Contexts
above 32K are labelled as not tested on this GPU; no 262K load or full-prompt
benchmark was run during this change.

Architecture reference: [Google Gemma 4 model card](https://ai.google.dev/gemma/docs/core/model_card_4).


## Watch a session live

The sidebar’s Learning live button appears only while a practice session is running.
It hides while idle, paused or finished. Settings → Learning → Watch learning live
remains available to open the viewer or start a supervised session. The button opens a dedicated viewer. It polls observed
status once per second while open and shows stage, the current synthetic problem,
review round, completed work out of 21 steps, elapsed time, request count, received
result character count, training checks and separately counted baseline/candidate
validation scores. Only checked training answers in valid JSON are shown; malformed
prose is labelled as invalid format. The viewer does not expose private reasoning
or raw model token streams. Activity events are capped at 100 and persisted in the
session report, with the last session restored after restarting the application.

Start practice now requests one supervised session, preserving the existing idle
learning preference. It requires a connected, ready model and respects foreground
work, transcoding, weight training and daily session limits. Stop practice cancels
that session without turning off the saved idle-learning preference. A candidate
that has not passed validation is not promoted. Watching renews an eight-second
lease so interacting with the viewer does not itself interrupt the session. Chat
submission, model switches and other V6 activity still preempt it. If the viewer
closes or disconnects, the lease expires and ordinary idle checks apply again.
No manual run starts merely by opening the viewer. Starting another request while
practice is active reuses that session.

UI validation uses --synthetic-learning on the isolated preview server. Its status
explicitly identifies a synthetic UI preview and its experience database is isolated
from the user's real lessons. Its scores are not model-quality measurements.
