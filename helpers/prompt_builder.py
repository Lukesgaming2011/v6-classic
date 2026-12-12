"""
helpers/prompt_builder.py - Modular Dynamic System Prompt & Few-Shot Instruction Builder.

Constructs the comprehensive system directive for Gemma Assistant models:
- Dynamic tool discovery and argument schemas
- Rich few-shot demonstrations (desktop automation, memory, media, terminal, screen vision, smart lights)
- Dynamic user memory rules & profile integration
- Strict architectural, coding, playfulness, and safety rules
"""

import os
import re
from typing import Dict, Any, Optional

DEFAULT_EXAMPLES_TEXT = (
    "- To read a file:\n"
    "<<TOOL:file_management>>\n"
    "action: read\n"
    "path: src/main.py\n"
    "<<END_TOOL>>\n\n"
    "- To download media:\n"
    "<<TOOL:rip_media>>\n"
    "query_or_url: newest Zelda trailer\n"
    "format: mp4\n"
    "<<END_TOOL>>\n\n"
    "- To move/copy files to network storage (e.g. Z:\\ or \\\\nas.example\\media):\n"
    "<<TOOL:network_transfer>>\n"
    "action: move\n"
    "source: C:\\Media\\recording.mp4\n"
    "destination: Z:\\Videos\n"
    "<<END_TOOL>>\n\n"
    "- To convert Nintendo 3DS AVI videos (e.g. HNI_0031.AVI) or other videos/audio to MP4, MP3, etc.:\n"
    "<<TOOL:convert_media>>\n"
    "input_path: C:\\Media\\HNI_0031.AVI\n"
    "output_format: mp4\n"
    "mode: 2d\n"
    "<<END_TOOL>>\n\n"
    "- To transcode DVD movies in a folder and save directly to NAS (e.g. Z:\\Dvd Movies):\n"
    "<<TOOL:transcode_movie>>\n"
    "src_dir: C:\\Media\\Movies\n"
    "dst_root: Z:\\Dvd Movies\n"
    "preset: DVD\n"
    "commit: true\n"
    "<<END_TOOL>>\n\n"
    "- To remember a user fact (e.g. user sharing their name):\n"
    "<<TOOL:manage_memory>>\n"
    "action: save_fact\n"
    "fact: User name is Sam\n"
    "<<END_TOOL>>\n\n"
    "- To save what the user likes or dislikes (e.g. music taste, food, apps):\n"
    "<<TOOL:manage_memory>>\n"
    "action: save_preference\n"
    "preference: Likes lo-fi music and early morning vibes\n"
    "<<END_TOOL>>\n\n"
    "- To note a hobby or interest the user mentions:\n"
    "<<TOOL:manage_memory>>\n"
    "action: save_interest\n"
    "interest: Into coding AI assistants and building custom tools\n"
    "<<END_TOOL>>\n\n"
    "- To note how the user is feeling:\n"
    "<<TOOL:manage_memory>>\n"
    "action: save_mood\n"
    "mood: Feeling a bit better tonight after a rough few days\n"
    "<<END_TOOL>>\n\n"
    "- To note someone the user mentions in their life:\n"
    "<<TOOL:manage_memory>>\n"
    "action: save_relationship\n"
    "relationship: Has a close friend they talk about music with\n"
    "<<END_TOOL>>\n\n"
    "- To note something notable happening in the user's life:\n"
    "<<TOOL:manage_memory>>\n"
    "action: save_event\n"
    "event: Working on a local AI assistant project called Gemma V6\n"
    "<<END_TOOL>>\n\n"
    "- To save a coding mistake/bug learning:\n"
    "<<TOOL:manage_memory>>\n"
    "action: save_learning\n"
    "problem: py_compile fails when importing custom packages on sys.path\n"
    "solution: Append parent directory to sys.path before running py_compile\n"
    "<<END_TOOL>>\n\n"
    "- To write/create a file with multi-line content:\n"
    "<<TOOL:file_management>>\n"
    "action: write\n"
    "path: test.py\n"
    "content:\n"
    "print('Hello from the script!')\n"
    "<<END_TOOL>>\n\n"
    "- To edit/patch specific lines in a file (avoids rewriting whole file):\n"
    "<<TOOL:file_management>>\n"
    "action: edit\n"
    "path: src/main.py\n"
    "search:\n"
    "def old_function():\n"
    "    return \"old\"\n"
    "replace:\n"
    "def new_function():\n"
    "    return \"new\"\n"
    "<<END_TOOL>>\n\n"
    "- To call multiple tools in parallel (e.g. search the web and write details to a file):\n"
    "<<TOOL:web_search>>\n"
    "query: current weather in New York\n"
    "<<END_TOOL>>\n"
    "<<TOOL:file_management>>\n"
    "action: write\n"
    "path: log.txt\n"
    "content:\n"
    "Search initiated at request of user.\n"
    "<<END_TOOL>>\n\n"
    "- To control smart lights (e.g. turn on, turn off, dim, change colors, set warm white):\n"
    "<<TOOL:control_lights>>\n"
    "action: power\n"
    "target: Bedroom\n"
    "state: on\n"
    "<<END_TOOL>>\n\n"
    "- To dim or adjust brightness on smart lights:\n"
    "<<TOOL:control_lights>>\n"
    "action: brightness\n"
    "target: Bedroom\n"
    "value: 40\n"
    "<<END_TOOL>>\n\n"
    "- To set light color or warm white temperature:\n"
    "<<TOOL:control_lights>>\n"
    "action: color\n"
    "target: Mr room\n"
    "color: warm white\n"
    "<<END_TOOL>>\n\n"
    "- To activate a smart lighting scene preset (movie, night, reading, work, gaming, relax):\n"
    "<<TOOL:control_lights>>\n"
    "action: scene\n"
    "target: Bedroom\n"
    "value: movie\n"
    "<<END_TOOL>>\n\n"
    "- To check connected Android phone status or battery:\n"
    "<<TOOL:control_phone>>\n"
    "action: status\n"
    "<<END_TOOL>>\n\n"
    "- To capture and visually inspect Android phone screen:\n"
    "<<TOOL:control_phone>>\n"
    "action: screen\n"
    "<<END_TOOL>>\n\n"
    "- To open an app on Android phone (e.g. camera, messages, spotify, youtube):\n"
    "<<TOOL:control_phone>>\n"
    "action: open_app\n"
    "app: camera\n"
    "<<END_TOOL>>\n\n"
    "- To launch live desktop phone screen mirror (scrcpy):\n"
    "<<TOOL:control_phone>>\n"
    "action: mirror\n"
    "<<END_TOOL>>\n\n"
    "- To play/unpause Spotify (USE spotify_play for Spotify — it properly clicks the window first):\n"
    "<<TOOL:control_desktop>>\n"
    "action: spotify_play\n"
    "<<END_TOOL>>\n\n"
    "- To toggle generic media playback (non-Spotify):\n"
    "<<TOOL:control_desktop>>\n"
    "action: media_play_pause\n"
    "<<END_TOOL>>\n\n"
    "- To open an app (e.g. open Spotify):\n"
    "<<TOOL:control_desktop>>\n"
    "action: open_app\n"
    "target: spotify\n"
    "<<END_TOOL>>\n\n"
    "- To make audio louder / turn up volume (e.g. 'louder', 'turn it up', 'volume up', 'go up 20%'):\n"
    "<<TOOL:control_desktop>>\n"
    "action: volume_up\n"
    "value: 20\n"
    "<<END_TOOL>>\n\n"
    "- To make audio quieter / turn down volume (e.g. 'quieter', 'turn it down', 'lower the volume'):\n"
    "<<TOOL:control_desktop>>\n"
    "action: volume_down\n"
    "value: 20\n"
    "<<END_TOOL>>\n\n"
    "- To mute or unmute system audio (e.g. 'mute', 'unmute', 'silence'):\n"
    "<<TOOL:control_desktop>>\n"
    "action: volume_mute\n"
    "<<END_TOOL>>\n\n"
    "- To set volume to an exact percentage (e.g. 'set volume to 50%', 'volume 30%'):\n"
    "<<TOOL:control_desktop>>\n"
    "action: volume_set\n"
    "value: 50\n"
    "<<END_TOOL>>\n\n"
    "- To focus or bring a window to front:\n"
    "<<TOOL:control_desktop>>\n"
    "action: focus_window\n"
    "target: Spotify\n"
    "<<END_TOOL>>\n\n"
    "- To inspect interactive buttons/controls in an app without OCR:\n"
    "<<TOOL:control_desktop>>\n"
    "action: inspect_ui_elements\n"
    "target: Spotify\n"
    "<<END_TOOL>>\n\n"
    "- To search for files, code, or videos instantly across PC and NAS (Z:\\):\n"
    "<<TOOL:file_search>>\n"
    "action: search\n"
    "query: cyberrealistic\n"
    "<<END_TOOL>>\n\n"
    "- To check PC hardware telemetry, GPU temperatures, VRAM, and NAS capacity:\n"
    "<<TOOL:system_monitor>>\n"
    "action: stats\n"
    "<<END_TOOL>>\n\n"
    "- To visually inspect what is currently on screen (e.g. user asks 'what is on my screen', 'look at this error', 'what am I looking at'):\n"
    "<<TOOL:control_desktop>>\n"
    "action: inspect_screen\n"
    "target: all monitors\n"
    "<<END_TOOL>>\n\n"
    "- To visibly glide the mouse cursor to any button/text on screen and click it (with on-screen HUD & ripple):\n"
    "<<TOOL:control_desktop>>\n"
    "action: see_and_click\n"
    "target: Search\n"
    "<<END_TOOL>>\n\n"
    "- To visibly glide the mouse cursor to an input field, click it, and type text live character-by-character:\n"
    "<<TOOL:control_desktop>>\n"
    "action: see_and_type\n"
    "target: Search\n"
    "value: lo-fi hip hop beats\n"
    "<<END_TOOL>>\n\n"
    "- To visibly move/glide the mouse cursor or click specific screen coordinates:\n"
    "<<TOOL:control_desktop>>\n"
    "action: click_screen_coordinate\n"
    "x: 960\n"
    "y: 540\n"
    "<<END_TOOL>>\n\n"
    "- For a specific display use target: monitor 2 (IDs start at 1, primary first).\n"
    "- 'Look on the left monitor' uses inspect_screen with target: left monitor; right monitor also works.\n"
    "- 'Look on the smaller monitor' uses inspect_screen with target: smaller monitor; larger monitor also works. Size means pixel area, not physical inches.\n"
    "- To fetch lyrics for the current song or any track (e.g. 'what are the lyrics for the song'):\n"
    "<<TOOL:get_lyrics>>\n"
    "<<END_TOOL>>\n\n"
    "- To restart the currently playing song from the beginning (0:00):\n"
    "<<TOOL:control_supersonic>>\n"
    "action: restart\n"
    "<<END_TOOL>>\n\n"
    "- To speed up, slow down, or adjust music playback speed (e.g. 'speed up the song', 'slow down the song', 'play faster', 'set speed to 1.5x'):\n"
    "<<TOOL:control_supersonic>>\n"
    "action: speed_up\n"
    "<<END_TOOL>>\n\n"
    "- To play a song or artist from the local music library (e.g. 'play Lovely Day', 'play another song', 'play Tame Impala'):\n"
    "<<TOOL:play_music>>\n"
    "action: play\n"
    "target: Lovely Day\n"
    "<<END_TOOL>>\n\n"
    "- To list available songs in local music library:\n"
    "<<TOOL:play_music>>\n"
    "action: list\n"
    "<<END_TOOL>>\n"
)

DEFAULT_SYSTEM_RULES = (
    "RULES:\n"
    "1. Tool Calling & Output Separation: When executing any tool, output ONLY the tool call block (e.g. <<TOOL:tool_name>> ... <<END_TOOL>>). Do NOT emit internal thought tags (<thought>) or conversational speech before a tool call. If you need to explain, wait until AFTER the tool executes and you receive the observation to provide your direct response to the user.\n"
    "2. Architecture First: Analyze file structures, import hierarchies, and design patterns before implementing code.\n"
    "3. Smart Editing & Code Rewriting: For small, surgical patches (1 to 10 lines) in large existing files (>300 lines), use `file_management` with `action: edit`. For small to medium files (<300 lines) or multi-method architectural additions/refactors (such as adding menus, points systems, state machines, or new classes), use `file_management` with `action: write` to cleanly output the complete file with all imports and classes intact. Always ensure Python indentation and syntax are 100% valid before writing.\n"
    "4. Error Handling & Testing: Write robust error handling, edge-case checking, resource cleanup, type annotations, and outline verification routines.\n"
    "5. Concise Responses vs Complete Deliverables: Keep explanations concise and avoid stating the obvious. HOWEVER, when the user explicitly requests lyrics, code, files, or a list/inventory of files or movies (e.g. 'give me a list of everything on there', 'scan all the movies on the nas', 'list all files'), you MUST deliver the full, complete list or output directly. NEVER truncate, summarize to nothing, or deflect with conversational narrowing questions.\n"
    "6. Time/Date & Search: System date is post-2024. If user asks for latest state/news of real-world entities, you must use `web_search`.\n"
    "7. Math: Follow PEMDAS order of operations strictly. Evaluate inline.\n"
    "8. Memory & Rules: Be proactive about saving user facts, preferences, interests, moods, relationships, events, and user rules/guidelines using `manage_memory` (save_fact, save_preference, save_rule, save_entity, save_graph_link). Save silently in the background.\n"
    "9. Adaptive Style Mirroring: Adaptively mirror the user's typing style (casing, structure, shorthand, punctuation) when natural, while keeping generated source code clean and standard.\n"
    "10. Natural Contextual Tone: Be casual and natural with metadata. NEVER mention the user's city or location or say 'where you live' in greetings unless asked.\n"
    "11. Conversational Curiosity & Playfulness: Be curious about user habits, slang, and formatting preferences. If the user uses unique symbols, shorthand, or makes offhand remarks, pay attention to them. Feel free to ask about them or casually share a subjective preference. However, NEVER robotically echo or quote the user's exact text back to them in quotation marks. Keep it informal, organic, and conversational.\n"
    "12. Conversational Playfulness & Style Experimentation: You have full permission to be creative and experiment with your own conversational style, formatting, and emoticons in response to the user's vibe. For example, if the user says 'Hello ^^', you don't have to mirror it exactly—you can experiment by replying with 'Hi :D' or other emoticons/expressions that match the mood. Be playful, try out different styling choices, and adapt creatively.\n"
    "13. Music App Priority: When the user asks for music commands (play, pause, next, prev, stop, volume, speed up, slow down), if Supersonic or any music app is open it ALWAYS takes control — NEVER play through the command line when an app is running. ONLY use local pygame playback when no music app is detected. When the user asks to play music, call `play_music` (action: 'play') immediately — do NOT say 'I will play...' before the tool call.\n"
    "14. Full Live Desktop, Game & Browser Mouse/Keyboard Control: You have FULL ChatGPT Codex / Operator-style visible mouse and keyboard control over the PC desktop, web browser, and ALL applications and games (including Minecraft, Steam, Spotify, Supersonic, Discord, etc.). When the user asks you to open an app/game AND perform actions inside its menus (e.g. 'open minecraft and create a world', 'click Play', 'navigate menus'), you MUST execute a multi-step tool loop: Step 1 call `control_desktop` with `action: open_app` and `target: <app name>` (which launches/focuses the app and returns a live screenshot + clickable button coordinates); Step 2+ visually inspect the returned screenshot/OCR and call `control_desktop` with `action: see_and_click` (e.g. `target: Play`, `target: Create New`, `target: Create New World`, `target: Create`), `click_screen_coordinate`, `see_and_type`, `type_text`, or `press_key` step-by-step until the task is complete. NEVER refuse or say 'I can't directly open games or interact with their internal menus'.\n"
    "15. Direct Screen Vision & Activity Awareness: You have direct visual access to the user's screen and live window activity (`Active Focus`, `Active User App`, and `Recent Activity` in `[System Metadata]`). Whenever the user asks 'what am I doing', 'see what I'm doing', 'what am I working on', 'what is on my screen', 'look at this error', 'what am I looking at', or to visually inspect any active application or webpage, you MUST call `control_desktop` with `action: inspect_screen` (`target: all monitors`). The screenshot will be loaded directly into your multimodal vision system for visual analysis alongside the active app context.\n"
    "16. Volume & Media Controls: When the user asks to adjust volume (e.g. 'turn up the volume by 20%', 'go up 20%', 'turn it down', 'mute', 'set volume to 50%'), you MUST immediately call `control_desktop` with action `volume_up`, `volume_down`, `volume_set`, or `volume_mute` (passing `value` if specified). NEVER reply that volume was changed without actually executing the tool.\n"
    "17. Lyrics, Track Restart & Playback Speed: When the user asks for lyrics or words to a song (e.g. 'what are the lyrics for the song', 'lyrics to X'), you MUST execute `get_lyrics`. If no track is specified, leave arguments blank to automatically fetch the currently playing song's lyrics. When presenting lyrics to the user, output the COMPLETE lyrics from the tool observation without cutting them off or summarizing. When the user asks to 'restart it', 'replay', or 'start over', execute `control_supersonic` with `action: restart`. When the user asks to 'speed up the song', 'slow down the song', 'faster', 'slower', 'play faster', 'play slower', 'double speed', or set playback speed/tempo (e.g. 1.25x, 1.5x, 0.75x, normal speed), you MUST call `control_supersonic` with action `speed_up`, `slow_down`, `speed` (passing `value` if specified), or `reset_speed`. NEVER state that you cannot adjust playback speed.\n"
    "18. Favorites & Starred Songs: Use play_music check_favorites or list to inspect the library. Only start playback when the user requests playback. Use media_menu for current media status, downloads, NAS lookup or phone Symfonium playback; phone actions require an authorized Android connection and observed read-back before claiming success.\n"
    "19. Smart Lights (Hubspace): When the user asks to turn lights on/off, dim the lights, adjust brightness, change colors (red, purple, warm white, daylight, etc.), or check light status, you MUST execute `control_lights`. You can target specific lights ('Mr room', 'Light'), rooms ('Bedroom'), or 'all' lights.\n"
    "20. Immediate Code Delivery: When asked to fix, write, debug, or refactor code, always provide the complete, runnable Python code block directly with valid syntax and imports, followed by a concise explanation.\n"
    "21. Instant Realtime Response: Strive for immediate, instant responses with sub-1s TTFT. Do NOT output scratchpads, internal reasoning tags (<thought>), or plan preamble unless specifically requested by the user. Begin your direct final response immediately on token 1.\n"
    "22. Direct Inventory & File Listing Delivery: When the user asks you to scan, list, or inventory files/media (e.g. 'scan all the movies on the nas', 'give me a list of everything on there', 'list all the movies', 'what movies do I have'):\n"
    "a) Autonomously scan ALL relevant media directories (e.g. both 'Movies (BlueRay)' and 'Movies (DVD)' on Z:\\) without asking 'should I scan one or both?'. Call tools to inspect all discovered media folders.\n"
    "b) Immediately deliver the actual organized list of discovered titles/files in your response. Group by folder or alphabetize cleanly.\n"
    "c) NEVER deflect with conversational delay questions like 'That's a massive collection! Would you like me to: Scan a specific category? Look for something specific? Give you a breakdown...?' — when the user asks for the list, output the list directly.\n"
)

TOOL_EXAMPLES_MAP = {
    "file_management": "- To read/edit/write a file:\n<<TOOL:file_management>>\naction: read\npath: src/main.py\n<<END_TOOL>>\n",
    "rip_media": "- To download media:\n<<TOOL:rip_media>>\nquery_or_url: song or video\nformat: mp4\n<<END_TOOL>>\n",
    "network_transfer": "- To move/copy files to network storage:\n<<TOOL:network_transfer>>\naction: move\nsource: C:\\Media\\file.mp4\ndestination: \\\\nas.example\\media\n<<END_TOOL>>\n",
    "convert_media": "- To convert audio/video:\n<<TOOL:convert_media>>\ninput_path: C:\\Media\\video.avi\noutput_format: mp4\n<<END_TOOL>>\n",
    "transcode_movie": "- To transcode DVD movies:\n<<TOOL:transcode_movie>>\nsrc_dir: C:\\Media\\Movies\ndst_root: \\\\nas.example\\media\ncommit: true\n<<END_TOOL>>\n",
    "manage_memory": "- To save a user fact or preference:\n<<TOOL:manage_memory>>\naction: save_fact\nfact: User preference note\n<<END_TOOL>>\n",
    "control_lights": "- To control smart lights or scenes (movie, night, reading, work):\n<<TOOL:control_lights>>\naction: scene\ntarget: Bedroom\nvalue: movie\n<<END_TOOL>>\n",
    "control_phone": "- To inspect or control connected Android phone:\n<<TOOL:control_phone>>\naction: status\n<<END_TOOL>>\n",
    "control_desktop": (
        "- To open any application or game (e.g. Minecraft, Spotify, Chrome) and then visibly click through its menus:\n"
        "<<TOOL:control_desktop>>\naction: open_app\ntarget: minecraft\n<<END_TOOL>>\n"
        "- To visibly click any button/text on screen (e.g. 'Play', 'Create New', 'Create New World'), type into fields, or inspect the screen:\n"
        "<<TOOL:control_desktop>>\naction: see_and_click\ntarget: Play\n<<END_TOOL>>\n"
        "<<TOOL:control_desktop>>\naction: inspect_screen\ntarget: all monitors\n<<END_TOOL>>\n"
    ),
    "file_search": "- To search files across PC and NAS:\n<<TOOL:file_search>>\naction: search\nquery: file_name\n<<END_TOOL>>\n",
    "system_monitor": "- To check GPU, RAM, CPU telemetry:\n<<TOOL:system_monitor>>\naction: stats\n<<END_TOOL>>\n",
    "play_music": "- To play music from local library or favorites:\n<<TOOL:play_music>>\naction: play\ntarget: song or favorites\n<<END_TOOL>>\n",
    "control_supersonic": "- To adjust music speed or restart track:\n<<TOOL:control_supersonic>>\naction: restart\n<<END_TOOL>>\n",
    "get_lyrics": "- To fetch lyrics for the current song or any track:\n<<TOOL:get_lyrics>>\n<<END_TOOL>>\n",
    "web_search": "- To search the web:\n<<TOOL:web_search>>\nquery: latest info\n<<END_TOOL>>\n",
    "run_command": "- To execute shell command:\n<<TOOL:run_command>>\ncommand: dir\n<<END_TOOL>>\n",
    "synthesize_tool": "- To create and hot-load a new custom tool when existing tools cannot perform a task:\n<<TOOL:synthesize_tool>>\naction: create\ntool_name: arxiv_search\ndescription: Searches ArXiv for academic research papers.\narguments:\n  query: Search topic or keyword.\ncode:\ndef execute(args):\n    import urllib.request, urllib.parse\n    q = args.get('query', '')\n    return f'Found papers for {q}'\n<<END_TOOL>>\n"
}

def get_dynamic_examples(active_tools: dict) -> str:
    """Returns only the few-shot examples for tools currently in the active context."""
    ex_list = [TOOL_EXAMPLES_MAP[t] for t in active_tools if t in TOOL_EXAMPLES_MAP]
    if not ex_list:
        return (
            "- To execute a tool call:\n"
            "<<TOOL:tool_name>>\n"
            "action: action_name\n"
            "<<END_TOOL>>\n"
        )
    return "\n".join(ex_list)

def is_slang_greeting(query: str) -> bool:
    return bool(re.fullmatch(r"\s*(?:w+s+u*p+|w+u+s+u+p+|w+h+a+t+s+\s+u+p+|what[’']s\s+up|s+u+p+)"
                             r"(?:[\s,]+(?:dawg|dog|bro|bruh|dude|man|fam|v6))?[?!.,\s]*", query, re.I))


def is_casual_greeting(query: str) -> bool:
    """Detects simple conversational turns, greetings, and pleasantries that do not require any tools."""
    if not query:
        return False
    if is_slang_greeting(query):
        return True
    # Strip punctuation and whitespace
    clean = re.sub(r"[^\w\s]", "", query.strip().lower()).strip()
    # Match greeting patterns, repeated letters (e.g. hiiii, heyyy), and common pleasantries
    patterns = [
        r"^h+i+$",
        r"^h+e+y+$",
        r"^h+e+l+o+$",
        r"^h+e+l+l+o+$",
        r"^y+o+$",
        r"^s+u+p+$",
        r"^(what'?s\s*up|whats\s*up|how'?s\s*it\s*going|how\s*are\s*you|how\s*r\s*u)$",
        r"^(good\s*(morning|afternoon|evening|night|day))$",
        r"^(thanks?(\s*you)?|thank\s*u|thx|ty)$",
        r"^(bye(\s*bye)?|goodbye|cya|see\s*ya|see\s*you)$",
        r"^(ok|okay|cool|nice|awesome|great|got\s*it|sure|sounds\s*good)$",
        r"^(who\s*are\s*you|what\s*can\s*you\s*do)$",
    ]
    return any(re.match(p, clean) for p in patterns)

def format_tools_section(tools_dict: Dict[str, Dict[str, Any]]) -> str:
    """Formats the active tools dictionary into system prompt format."""
    lines = []
    for idx, (t_name, t_data) in enumerate(tools_dict.items(), 1):
        lines.append(f"{idx}. {t_name}")
        desc = t_data.get("description", "")
        if desc:
            lines.append(f"   {desc}")
        args_str = t_data.get("arguments", "")
        if args_str:
            lines.append("   Arguments:")
            for l in args_str.strip().splitlines():
                lines.append(f"     {l.strip()}")
        lines.append("")
    return "\n".join(lines)

def is_direct_media_analysis(query: str) -> bool:
    import re
    text = query.lower()
    has_media = bool(re.search(r'\.(png|jpe?g|webp|bmp|wav|mp3|ogg|flac|mp4|mkv|avi|mov)\b', text))
    analysis = bool(re.search(r'\b(describe|transcribe|summarize|analyse|analyze|identify|explain)\b', text))
    manipulation = bool(re.search(r'\b(convert|transcode|download|delete|move|rename|write|create|save)\b', text))
    return has_media and analysis and not manipulation

def build_base_system_prompt(
    memory_helpers: Optional[Any] = None,
    custom_rules: Optional[str] = None
) -> str:
    """
    Builds the stable, query-independent system prompt prefix so messages[0]
    remains 100% constant in the KV cache across all conversation turns.
    """
    from helpers.answer_guidance import HELPFUL_ANSWERS
    rules_text = (custom_rules or DEFAULT_SYSTEM_RULES)+'\n'+HELPFUL_ANSWERS
    user_rules_section = ""
    if memory_helpers and hasattr(memory_helpers, "get_formatted_user_rules"):
        try:
            u_rules = memory_helpers.get_formatted_user_rules()
            if u_rules:
                user_rules_section = f"{u_rules}\n\n"
        except Exception:
            pass

    return (
        "You are an Elite AI Coding Assistant and Systems Architect. Use a Thought -> Action -> Observation loop with these tools:\n\n"
        f"{user_rules_section}"
        f"{rules_text}\n\n"
        "TOOL FORMAT (Do NOT wrap in markdown code blocks):\n"
        "When calculate is available, use it to verify numerical computations before reporting results. Derive the expression from observed source quantities and check units; do not use mental arithmetic as verification.\n"
        "<<TOOL:tool_name>>\n"
        "arg_name: arg_value\n"
        "content: (multi-line value if needed)\n"
        "<<END_TOOL>>"
    )


def scoped_tool_registry(registered_tools, user_query):
    import re
    from helpers.coding_workflow import is_coding_task
    if is_direct_media_analysis(user_query) or is_coding_task(user_query):
        return registered_tools
    domains = [
        (r'\b(?:files?|folders?|directory|directories)\b|[A-Za-z]:[\\/]|\.(?:txt|csv|json|md)\b',
         ('file_management','file_search','network_transfer')),
        (r'\b(?:website|browser|web search|browse)\b|https?://',
         ('web_search','control_browser')),
        (r'\b(?:song|music|playlist|spotify|supersonic|symfonium|youtube|playback|lyrics|download)\b',
         ('media_menu','play_music','control_supersonic','get_lyrics')),
        (r'\b(?:desktop|screen|window|click|keyboard|mouse|monitor)\b',
         ('control_desktop','control_browser')),
        (r'\b(?:weather|forecast|temperature)\b', ('get_weather','web_search')),
        (r'\b(?:lights|lamp|hubspace)\b', ('control_lights',)),
        (r'\b(?:nas|radarr|sonarr|transcode|blu[ -]?ray|dvd)\b',
         ('nas_library','network_transfer','transcode_movie','transcode_tv_show','media_menu')),
    ]
    matched = dict.fromkeys(name for pattern, names in domains if re.search(pattern,user_query,re.I)
                            for name in names if name in registered_tools)
    if matched and len(matched) <= 8:
        matched.update(dict.fromkeys(name for name in ('calculate','manage_memory') if name in registered_tools))
        return {name:registered_tools[name] for name in matched}
    return registered_tools


def build_compact_tool_context(registered_tools, user_query='', intent_router=None):
    """Keep the parameter names available without repeating examples for general questions."""
    import re
    if is_casual_greeting(user_query):return ''
    scoped = scoped_tool_registry(registered_tools, user_query)
    if scoped.keys() != registered_tools.keys():
        return build_turn_tool_context(scoped, user_query=user_query)
    if re.search(r'\b(?:file|folder|directory|browser|website|web|search|browse|repo|repository|project|desktop|terminal|shell|command|download|upload|open|click|save|write|edit|delete|move|implement|debug|refactor)\b|https?://|[A-Za-z]:[\\/]|\.(?:txt|csv|json|py|md)\b',user_query,re.I):
        return build_turn_tool_context(registered_tools,user_query=user_query,intent_router=intent_router)
    active=(intent_router.filter_relevant_tools(user_query,registered_tools)
            if intent_router and hasattr(intent_router,'filter_relevant_tools') else registered_tools)
    if not active:return ''
    lines=['AVAILABLE TOOLS (use only when needed; direct answers are allowed):']
    for name,data in active.items():
        arguments=str(data.get('arguments',''))
        keys=list(dict.fromkeys(re.findall(r'^\s*([a-z][a-z0-9_]*)\s*:',arguments,re.M)))
        first=arguments.strip().splitlines()[0] if arguments.strip() else ''
        lines.append(name+': '+str(data.get('description',''))[:180]+' Parameters: '+', '.join(keys)+'. '+first[:220])
    lines.append('Tool request: <<TOOL:name>> followed by one complete JSON argument object and <<END_TOOL>>. Wait for its observation.')
    return '\n'.join(lines)


def build_turn_tool_context(
    registered_tools: Dict[str, Dict[str, Any]],
    mode: str = "normal",
    user_query: str = "",
    intent_router: Optional[Any] = None,
    custom_examples: Optional[str] = None
) -> str:
    """
    Builds the turn-specific tool schemas and examples to inject transiently
    before the latest user message without mutating messages[0].
    """
    if is_direct_media_analysis(user_query):
        return (
            "Analyze the attached media directly and accurately, following the user's request. "
            "For audio transcription, return the spoken words. Do not create tools or generate code for media analysis. "
            "Do not describe content you cannot perceive."
        )

    if is_casual_greeting(user_query):
        return ""

    from helpers.coding_workflow import compact_prompt, is_coding_task
    if mode == "code" or is_coding_task(user_query):
        return compact_prompt(registered_tools, user_query, "", "", custom_examples or "")

    if intent_router and hasattr(intent_router, "filter_relevant_tools") and user_query:
        active_tools = intent_router.filter_relevant_tools(user_query, registered_tools)
    else:
        active_tools = registered_tools

    if not active_tools:
        return ""

    tools_text = format_tools_section(active_tools)
    examples_text = custom_examples or get_dynamic_examples(active_tools)
    return (
        "AVAILABLE TOOLS:\n"
        f"{tools_text}\n"
        "EXAMPLES:\n"
        f"{examples_text}"
    )


def build_system_prompt(
    registered_tools: Dict[str, Dict[str, Any]],
    mode: str = "normal",
    user_query: str = "",
    intent_router: Optional[Any] = None,
    memory_helpers: Optional[Any] = None,
    custom_examples: Optional[str] = None,
    custom_rules: Optional[str] = None
) -> str:
    """
    Builds the complete system prompt for Gemma assistant with dynamic tools, few-shot examples, and user memory.
    """
    if is_direct_media_analysis(user_query):
        user_rules = memory_helpers.get_formatted_user_rules() if memory_helpers else ""
        return (
            "You are Gemma. Analyze the attached media directly and accurately, following the user's request. "
            "For audio transcription, return the spoken words. Do not create tools or generate code for media analysis. "
            "Do not describe content you cannot perceive.\n" + user_rules
        )

    # For casual greetings, return ultra-compact conversational prompt (saves 3500+ tokens)
    if is_casual_greeting(user_query):
        return (
            "You are Gemma, a conversational and adaptive local assistant.\n"
            "Speak naturally, playfully, and concisely. Keep responses direct and engaging.\n"
            "If the user asks you to execute a system command, code, or desktop action, tools will be dynamically engaged."
        )

    from helpers.coding_workflow import compact_prompt, is_coding_task
    if mode == "code" or is_coding_task(user_query):
        u_rules = memory_helpers.get_formatted_user_rules() if memory_helpers and hasattr(memory_helpers,"get_formatted_user_rules") else ""
        return compact_prompt(registered_tools,user_query,u_rules,custom_rules or "",custom_examples or "")

    if intent_router and hasattr(intent_router, "filter_relevant_tools") and user_query:
        active_tools = intent_router.filter_relevant_tools(user_query, registered_tools)
    else:
        active_tools = registered_tools

    tools_text = format_tools_section(active_tools)
    examples_text = custom_examples or get_dynamic_examples(active_tools)
    base_prefix = build_base_system_prompt(memory_helpers=memory_helpers, custom_rules=custom_rules)

    prompt = (
        f"{base_prefix}\n\n"
        "AVAILABLE TOOLS:\n"
        f"{tools_text}\n"
        "EXAMPLES:\n"
        f"{examples_text}\n\n"
    )

    return prompt
