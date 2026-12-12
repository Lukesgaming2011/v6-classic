"""Settings labels; model-facing tool descriptions are kept in tool definitions."""

GROUPS = {
    "Research & reasoning": {
        "web_search": ("Web search", "Search public websites for information."),
        "get_weather": ("Weather", "Look up conditions and forecasts."),
        "calculate": ("Calculator", "Evaluate arithmetic and numeric expressions."),
        "reasoning_check": ("Logic checker", "Check a logical expression against supplied values."),
        "evaluate_candidates": ("Compare options", "Score options against criteria you provide."),
        "search_project_evidence": ("Project evidence", "Find supporting details in local project files."),
        "verify_code": ("Code checks", "Check code with supported local validators."),
    },
    "Files & desktop": {
        "file_search": ("File search", "Find files on this computer."),
        "file_management": ("File management", "Read, edit, move, and manage files and folders."),
        "network_transfer": ("Network file transfer", "Transfer files between supported local and network locations."),
        "control_desktop": ("Desktop control", "Inspect and interact with Windows apps."),
        "control_browser": ("Browser control", "Open pages and interact with the browser."),
        "control_webcam": ("Webcam", "Capture images from your webcam."),
        "control_phone": ("Phone control", "Interact with a connected, authorized phone."),
        "control_lights": ("Lights", "Control configured smart lights and run timed, beat-synced DJ mode."),
    },
    "Music, video & images": {
        "media_menu": ("Media sidebar", "Read what's playing and use available sidebar actions."),
        "nas_library": ("NAS library", "Check storage and service health, and add requested titles through Sonarr or Radarr."),
        "control_player": ("Playback controls", "Pause, skip, and seek in supported players."),
        "control_supersonic": ("Supersonic", "Control playback in the Supersonic desktop player."),
        "play_music": ("Play music", "Find and start music in a supported player."),
        "get_lyrics": ("Lyrics lookup", "Look up lyrics by song and artist."),
        "music_downloader": ("Music downloads", "Save audio from supported sources."),
        "rip_media": ("Media extraction", "Extract media from supported inputs."),
        "rip_movie_disc": ("Disc extraction", "Copy a movie from a supported disc."),
        "transcode_movie": ("Movie transcoding", "Queue a movie conversion and check its progress."),
        "transcode_tv_show": ("TV transcoding", "Queue conversions for TV episodes."),
        "convert_media": ("Media conversion", "Convert a local audio or video file."),
        "convert_image": ("Image conversion", "Convert an image to another format."),
        "adjust_image": ("Image adjustments", "Adjust properties of an existing image."),
    },
    "Memory & coordination": {
        "manage_memory": ("Manage memory", "Review, save, or remove personal memories."),
        "recall_context": ("Recall context", "Find relevant context from earlier conversations."),
        "project_scratchpad": ("Project scratchpad", "Keep local notes that V6 can reuse in the same saved chat."),
        "manage_subagents": ("Subagents", "Delegate parts of a task and review their results."),
    },
    "System & developer tools": {
        "sandbox_tools": ("Reusable sandbox tools", "Create, test, and run saved JavaScript tools in isolation."),
        "run_command": ("Local commands", "Run supported commands on this computer."),
        "synthesize_tool": ("Native tool synthesis", "Inspect or manage tools from the legacy native tool builder."),
        "system_auto_repair": ("System repair", "Run supported diagnostics and repair actions."),
        "system_monitor": ("System monitor", "Check computer health and resource usage."),
    },
}


def settings_inventory(catalog, disabled):
    remaining = set(catalog)
    rows = []
    for group, entries in GROUPS.items():
        for name, (label, description) in sorted(entries.items(), key=lambda item: item[1][0].casefold()):
            if name in remaining:
                rows.append(dict(name=name, label=label, description=description, group=group, enabled=name not in disabled))
                remaining.remove(name)
    for name in sorted(remaining):
        rows.append(dict(name=name, label=name.replace('_', ' ').capitalize(),
                         description='Additional native tool.', group='Other tools', enabled=name not in disabled))
    return rows
