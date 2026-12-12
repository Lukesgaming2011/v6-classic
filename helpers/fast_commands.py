"""Narrow, deterministic shortcuts through the normal tool executor."""
import re
import time
from decimal import Decimal


def text_of(message):
    content = message.get("content", "")
    if isinstance(content, str): return content
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return ""


def parse_command(query, messages=()):
    # Match the whole request; compound instructions always go to the model.
    from helpers.dj_lights import parse_command as dj_command
    dj = dj_command(query)
    if dj:
        return 'control_lights', dj
    from helpers.image_requests import parse as image_request
    image=image_request(query)
    if image:return 'adjust_image',image
    movie = re.fullmatch(r'''\s*(?:(?:can|could|would) you )?(?:please )?transcode (?:the )?movies (?:here|in|from) ["']([^"']+)["'] to(?: here)? ["']([^"']+)["'](?: use (?:the )?(basic blue[ -]?ray|blue[ -]?ray basic|dvd|blue[ -]?ray)(?: movie| preset)?)?[.!?]?\s*''', query, re.I)
    if movie:
        preset = movie[3] or 'DVD'
        return 'transcode_movie',dict(action='start',src_dir=movie[1],dst_root=movie[2],preset=preset,commit=True)
    if re.fullmatch(r'\s*(?:show |check )?(?:transcod(?:e|ing)|encoding)(?: (?:progress|status))?[.!?]?\s*',query,re.I):
        return 'transcode_movie',dict(action='status')
    text = re.sub(r"[.!?]+$", "", query.strip().lower()).strip()
    text = re.sub(r"^(?:can|could|would) (?:you|u) (?:please )?", "", text)
    text = re.sub(r"^(?:please|plz|pls)\s+|\s+(?:please|plz|pls)$", "", text).strip()
    yt_text=re.sub(r'^(?:(?:mb|please|plz|pls|js|just|can u|can you)\s+)+','',text)
    recent_youtube=any(re.search(r'\b(?:youtube|yt)\b',text_of(m),re.I) for m in messages[-8:])
    query=None;position=''
    match=re.fullmatch(r'(?:play|start) (.+?) on (?:youtube|yt)',yt_text)
    if match:query=match[1]
    if re.fullmatch(r'open (?:youtube|yt)(?: then)?(?: and)? (?:play|start) (?:some |sum )?music(?: on there)?',yt_text):query='music'
    if re.fullmatch(r'(?:play|start) (?:some |sum )?music i have (?:youtube|yt) open(?:ed)?',yt_text):query='music'
    match=re.fullmatch(r'(?:open|play|click(?: on)?) (.+?) (?:in|at|on) (?:the )?(bottom right|bottom left|top right|top left)(?: corner)?',yt_text)
    if match and recent_youtube:
        query=match[1];position=match[2]
    if query:
        query=re.sub(r'^(?:some |sum |the )?(?:video(?: of)? |vid(?: of)? )?','',query).strip()
        return 'control_desktop',dict(action='play_youtube_video',target=query,position=position)
    if re.fullmatch(r'(?:check|show) (?:youtube|yt) (?:playback|player)(?: status)?',yt_text):
        return 'control_desktop',dict(action='playback_status')
    if text in ("mute", "mute volume", "unmute", "unmute volume"):
        return "control_desktop", {"action": "volume_mute", "value": not text.startswith("unmute")}
    desktop_actions = {"volume up": "volume_up", "volume down": "volume_down"}
    if text in desktop_actions:
        return "control_desktop", {"action": desktop_actions[text]}
    volume = re.fullmatch(r"(?:set |turn )?(?:(?:my|the) )?volume (?:to )?(\d{1,3})\s*%?", text)
    if volume and 0 <= int(volume[1]) <= 100:
        return "control_desktop", {"action": "volume_set", "value": int(volume[1])}
    if re.fullmatch(r"(?:(?:turn|shut|switch|put) off (?:(?:the|my|all) )?lights|(?:turn )?(?:(?:the|my|all) )?lights (?:back )?off)", text):
        return "control_lights", {"action": "power", "state": "off", "target": "all"}
    if re.fullmatch(r"(?:(?:turn|switch|put) on (?:(?:the|my|all) )?lights|(?:turn )?(?:(?:the|my|all) )?lights (?:back )?on)", text):
        return "control_lights", {"action": "power", "state": "on", "target": "all"}
    light_level = re.fullmatch(r"(?:set |turn |dim )?(?:(?:my|the|all) )?lights (?:to )?(\d{1,3})\s*%", text)
    if light_level and 0 <= int(light_level[1]) <= 100:
        return "control_lights", {"action": "brightness", "value": int(light_level[1]), "target": "all"}
    actions = {"pause": "pause", "resume": "resume", "unpause": "resume",
               "stop": "stop", "skip": "next", "next": "next", "next track": "next",
               "previous": "prev", "previous track": "prev", "skip this": "next"}
    if text in ("back to the music", "back to music"):
        return "play_music", {"action": "resume"}
    match = re.fullmatch(r"(pause|resume|unpause|stop)(?: (?:the |my )?(?:music|song|track|playback))", text)
    if match: return "play_music", {"action": actions[match[1]]}
    recent_music = any(re.search(r"\b(music|supersonic|spotify|play_music|track|playlist)\b",
                                text_of(m), re.I) for m in messages[-12:])
    if text in actions and recent_music:
        return "play_music", {"action": actions[text]}
    if text in ("play again", "play it again", "start again", "continue") and recent_music:
        return "play_music", {"action": "resume"}
    if re.fullmatch(r"(?:play|start) (?:some |sum |my |random |the )?music(?: for (?:me|meh))?", text):
        return "play_music", {"action": "play", "target": ""}
    if re.fullmatch(r"play (?:my |some )?(?:favorites|favourites|starred songs)", text):
        return "play_music", {"action": "play", "target": "favorites"}
    if re.fullmatch(r"(?:play|start) (?:my |the )?(?:newest|latest|most recently added)(?: (?:song|track|one))? (?:in|from) (?:my |the )?(?:favorites|favourites|starred songs)",text):
        return "play_music", {"action": "play_newest_favorite"}
    return None


def local_time_reply(query):
    if not re.fullmatch(r"\s*(?:wait[, ]+)?(?:what time is it|what(?:'s| is) (?:the )?time)(?: (?:right now|now|here))?[\s?!.'<>~]*",query,re.I):
        return None
    from datetime import datetime
    return 'It’s '+datetime.now().astimezone().strftime('%I:%M %p %Z').lstrip('0')+'.'


def simple_equality_reply(query):
    number = r'[+-]?[0-9]{1,32}(?:\.[0-9]{1,32})?'
    match = re.fullmatch(
        rf"\s*(?:(?:what(?:['’]?s| is)|is|does)\s+)?({number})\s*"
        rf"(?:==?|equals?)\s*({number})\s*[?!]?\s*", query, re.I,
    )
    if match:
        left, right = match.groups()
        return f'Yes, {left} = {right}.' if Decimal(left) == Decimal(right) else f'No, {left} ≠ {right}.'
    return None

def try_execute(query, messages, execute, registered_tools, received_at=None):
    received = time.perf_counter() if received_at is None else received_at
    command = parse_command(query, messages)
    if command is None or command[0] not in registered_tools: return None
    began = time.perf_counter()
    from helpers.command_timing import active, mark
    timing = {"received": received, "events": []}
    token = active.set(timing)
    mark("executor_start")
    try:
        result = str(execute(*command))
    except Exception as exc:
        result = f"Error: {type(exc).__name__}: {exc}"
    finally:
        mark("executor_end")
        timing["total_ms"] = round((time.perf_counter()-received)*1000, 2)
        active.reset(token)
    if command[1]['action'] in ('play_youtube_video','playback_status'):
        import json
        try:
            data=json.loads(result)
            if data.get('verified') is True:
                result='YouTube’s player shows “'+str(data.get('title') or command[1].get('target','the video'))+'” playing.'
            else:result="I couldn't verify YouTube playback: "+str(data.get('error') or 'The player did not report that it was playing.')
        except (ValueError,TypeError,AttributeError):
            result="I couldn't verify YouTube playback: "+result[:700]
    elif command[0]=='adjust_image':
        import json
        try:
            data=json.loads(result)
            result='Saved and checked a darker copy: '+data['path'] if data.get('status')=='success' and data.get('verified') else 'Image adjustment did not complete: '+str(data.get('error') or result)
        except (ValueError,KeyError,TypeError):result='Image adjustment could not be verified: '+result[:500]
    elif command[0]=='transcode_movie' and command[1]['action']=='start':
        import json
        try:
            data=json.loads(result)
            result=f"Queued {data['files']} movie(s) with the {data['preset']} preset. You can follow progress or stop encoding in the media bar."
        except (ValueError,KeyError,TypeError):pass
    elif command[0]=='control_player':
        import json
        try:
            data=json.loads(result);player=data.get('state',{})
            if data.get('status')=='success' and data.get('verified'):
                result=('Playing '+str(player.get('title') or 'media')+' in V6.' if player.get('playing') else 'V6 player is paused.')
            else:result=str(data.get('error') or "The V6 player didn't verify that command.")
        except (ValueError,TypeError,AttributeError):result="The V6 player didn't verify that command: "+result[:500]
    # A failed tool must not be retried implicitly through model generation.
    return {"reply": result[:1500], "seconds": time.perf_counter() - began,
            "tool": command[0], "action": command[1]["action"], "timing": timing}
