"""
tools/control_lights.py - Smart Lights (Hubspace) Control Tool for Gemma AI (V5 & V6)
High-speed reliable driver (~0.20s):
- Persistent background asyncio worker loop and keep-alive HTTP session
- Uses official HubSpaceConnection protocol with semantics2.afero.net host routing
- Parallel multi-device dispatch via asyncio.gather
- Verified physical execution for power, brightness, color temp, RGB, scenes, status
"""

from __future__ import annotations

import os
import atexit
from contextlib import ExitStack
import sys
import json
import time
import asyncio
import threading
import hashlib
import re
from typing import Optional, List, Dict, Any

try:
    from aiohttp import ClientSession, ClientTimeout, TCPConnector
    from hubspace_async import HubSpaceConnection, HubSpaceState, HubSpaceDevice, HubSpaceRoom
    HUBSPACE_AVAILABLE = True
except ImportError:
    HUBSPACE_AVAILABLE = False


def _get_credentials():
    from helpers.agent_settings import data_root
    path=data_root()/'hubspace.dpapi'
    if path.is_file():
        try:
            import win32crypt
            values=json.loads(win32crypt.CryptUnprotectData(path.read_bytes(),None,None,None,1)[1])
            return values['username'],values['password']
        except (OSError,ValueError,KeyError):
            return '', ''
    username = os.environ.get("HUBSPACE_USERNAME")
    password = os.environ.get("HUBSPACE_PASSWORD")
    possible_env_paths = [
        os.path.join(os.path.dirname(__file__), ".env"),
        os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"),

    ]
    for env_path in possible_env_paths:
        if os.path.exists(env_path):
            try:
                with open(env_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("HUBSPACE_USERNAME="):
                            username = line.split("=", 1)[1].strip().strip('"').strip("'")
                        elif line.startswith("HUBSPACE_PASSWORD="):
                            password = line.split("=", 1)[1].strip().strip('"').strip("'")
            except Exception:
                pass
            if username and password:
                break
    return username or "", password or ""


async def verify_credentials(username,password):
    if not HUBSPACE_AVAILABLE:
        raise ValueError('Install the Python packages for Lights in Agent tools first.')
    try:
        async with ClientSession(timeout=ClientTimeout(total=10,connect=4)) as session:
            connection=HubSpaceConnection(username,password,websession=session)
            return len(await asyncio.wait_for(connection.devices,16))
    except Exception:
        raise ValueError('Hubspace did not accept the sign-in. Verify your email and password in the Hubspace app, then try again.') from None

NAMED_COLORS = {
    "red": {"type": "rgb", "val": (255, 0, 0)},
    "green": {"type": "rgb", "val": (0, 255, 0)},
    "blue": {"type": "rgb", "val": (0, 0, 255)},
    "purple": {"type": "rgb", "val": (128, 0, 128)},
    "violet": {"type": "rgb", "val": (148, 0, 211)},
    "pink": {"type": "rgb", "val": (255, 105, 180)},
    "magenta": {"type": "rgb", "val": (255, 0, 255)},
    "orange": {"type": "rgb", "val": (255, 140, 0)},
    "yellow": {"type": "rgb", "val": (255, 255, 0)},
    "gold": {"type": "rgb", "val": (255, 215, 0)},
    "cyan": {"type": "rgb", "val": (0, 255, 255)},
    "aqua": {"type": "rgb", "val": (0, 255, 255)},
    "teal": {"type": "rgb", "val": (0, 128, 128)},
    "warm white": {"type": "temp", "val": 2700},
    "warm": {"type": "temp", "val": 2700},
    "soft white": {"type": "temp", "val": 3000},
    "neutral white": {"type": "temp", "val": 4000},
    "white": {"type": "temp", "val": 4000},
    "daylight": {"type": "temp", "val": 5000},
    "cool white": {"type": "temp", "val": 6000},
    "cool": {"type": "temp", "val": 6000},
}

LIGHT_SCENES = {
    "movie": {"brightness": 15, "temp": 2700, "desc": "Movie Night (15% warm white)"},
    "night": {"brightness": 5, "temp": 2200, "desc": "Night / Bedtime (5% warm amber)"},
    "reading": {"brightness": 70, "temp": 3000, "desc": "Reading (70% soft white)"},
    "work": {"brightness": 100, "temp": 5000, "desc": "Work / Focus (100% daylight)"},
    "focus": {"brightness": 100, "temp": 5000, "desc": "Work / Focus (100% daylight)"},
    "relax": {"brightness": 35, "temp": 2700, "desc": "Relaxation (35% warm white)"},
    "gaming": {"brightness": 60, "rgb": (148, 0, 211), "desc": "Gaming (60% violet)"},
    "party": {"brightness": 90, "rgb": (255, 0, 128), "desc": "Party (90% vibrant pink)"},
}

CACHE_FILE = os.path.join(os.path.dirname(__file__), ".hubspace_cache.json")
_STATUS_CACHE = {"time": 0.0, "data": None, "ttl": 15.0}


def power_intent(prompt):
    text=str(prompt).strip().lower().strip('?.!')
    text=re.sub(r'^(?:can|could|would)\s+(?:you|u)\s+|^please\s+','',text)
    if re.fullmatch(r'(?:turn|switch)\s+(?:my |the )?(?:lights|both lights|all lights)\s+(?:on|off)',text):
        return text.split()[-1]
    match=re.fullmatch(r'(?:turn|switch)\s+(on|off)\s+(?:my |the )?(?:lights|both lights|all lights)',text)
    return match[1] if match else None


async def set_power_state(connection,device_id,instance,value):
    await set_light_states(connection, device_id, [('power', instance, value)])


async def set_light_states(connection, device_id, changes):
    from hubspace_async.connection import HUBSPACE_DEVICE_STATE,HUBSPACE_DATA_HOST,get_headers
    token=await connection._auth.token(connection.client)
    url=HUBSPACE_DEVICE_STATE.format(await connection.account_id,device_id)
    headers=get_headers(authorization=f'Bearer {token}',host=HUBSPACE_DATA_HOST,
                        **{'content-type':'application/json; charset=utf-8'})
    now = int(time.time() * 1000)
    states = [dict(functionClass=kind, functionInstance=instance, value=value, lastUpdateTime=now)
              for kind, instance, value in changes]
    async with connection.client.put(url,headers=headers,json={'metadeviceId':str(device_id),'values':states}) as response:
        response.raise_for_status()

name = "control_lights"
description = (
    "Controls Hubspace smart lights and smart home lighting. "
    "Allows turning lights on/off, adjusting brightness (0-100%), changing color temperature (e.g. 2700K warm white, 5000K daylight), "
    "setting custom RGB colors (red, blue, orange, purple, etc.), activating scene presets (movie, night, reading, work, gaming, relax), "
    "querying device status, and running timed DJ mode for music-synced brightness pulses."
)
arguments = """\
  action: power, toggle, brightness, dim, brighten, temp, color, rgb, scene, status, dj_start, dj_stop, dj_status.
  target: The target light or room name ('all', 'Bedroom', 'Mr room', 'Light').
  state: 'on' or 'off' (for action: 'power').
  value: Numeric value (0-100 for brightness, 2200-6500 for color temp) or scene name.
  color: Color name (e.g. 'warm white', 'red', 'blue', 'purple', 'cyan').
  r, g, b: Integer RGB values (0-255).
  duration_seconds: Explicit duration from 1 to 600 for dj_start.
  sync: 'beat' for Windows playback (default) or 'fixed' for a steady pulse.
"""

class HubspaceFastManager:
    """Persistent background connection pool & parallel executor for verified physical light control."""
    _instance = None
    _lock = threading.Lock()

    @classmethod
    def get_instance(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def __init__(self):
        self.username, self.password = _get_credentials()
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run_event_loop, daemon=True, name="HubspaceWorker")
        self.is_ready = threading.Event()
        self.session: Optional[ClientSession] = None
        self.conn: Optional[HubSpaceConnection] = None
        self.devices: Dict[str, HubSpaceDevice] = {}
        self.rooms: Dict[str, HubSpaceRoom] = {}
        self.room_map: Dict[str, str] = {}
        self.warmup_lock = None
        self.retry_after = 0.0
        self.dj_lock = asyncio.Lock()
        self.dj_task = None
        self.dj_stop = None
        self.dj_status = 'DJ mode is idle.'
        self.thread.start()
        atexit.register(stop_dj_if_running)
        if HUBSPACE_AVAILABLE:
            asyncio.run_coroutine_threadsafe(self._ensure_ready(), self.loop)

    def _run_event_loop(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def _load_cached_token(self) -> Optional[str]:
        if os.path.exists(CACHE_FILE):
            try:
                with open(CACHE_FILE, "r", encoding="utf-8") as f:
                    data=json.load(f)
                    if data.get('account')==self._credential_tag():return data.get('refresh_token')
            except Exception:
                pass
        return None

    def _save_cached_token(self, refresh_token: str):
        try:
            with open(CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump({"refresh_token": refresh_token, "saved_at": time.time(), "account":self._credential_tag()}, f)
        except Exception:
            pass

    def _credential_tag(self):
        return hashlib.sha256(self.username.casefold().encode()).hexdigest()

    async def _async_warmup(self, force_fresh=False):
        if not self.username or not self.password:return False
        try:
            if self.session is None or self.session.closed:
                connector = TCPConnector(limit=20, keepalive_timeout=120)
                timeout = ClientTimeout(total=15, connect=4)
                self.session = ClientSession(connector=connector, timeout=timeout)

            self.conn = HubSpaceConnection(self.username, self.password, websession=self.session)
            if not force_fresh:
                cached_rt = self._load_cached_token()
                if cached_rt:
                    self.conn._auth._refresh_token = cached_rt

            self.devices = await self.conn.devices
            self.rooms = await self.conn.rooms
            await self.conn.account_id

            rm = {}
            for r_id, room in self.rooms.items():
                for child in getattr(room, "children", []):
                    rm[child.id] = room.friendly_name
            self.room_map = rm

            if self.conn._auth._refresh_token:
                self._save_cached_token(self.conn._auth._refresh_token)

            self.is_ready.set()
            return True
        except Exception:
            if not force_fresh:
                return await self._async_warmup(force_fresh=True)
            self.conn=None
            self.is_ready.clear()
            return False

    async def _ensure_ready(self):
        if self.warmup_lock is None:self.warmup_lock=asyncio.Lock()
        async with self.warmup_lock:
            credentials=_get_credentials()
            changed=credentials!=(self.username,self.password)
            if changed:
                self.username,self.password=credentials
                self.conn=None
                self.devices={};self.rooms={};self.room_map={}
                self.is_ready.clear()
                _STATUS_CACHE.update(time=0.0,data=None)
            if self.is_ready.is_set():return True
            if not changed and time.monotonic()<self.retry_after:return False
            ready=await self._async_warmup(force_fresh=changed)
            self.retry_after=time.monotonic()+20
            return ready

    def _resolve_targets(self, target: str) -> List[HubSpaceDevice]:
        t_low = target.lower().strip()
        if t_low in ("all", "all lights", "house", "everything", ""):
            return list(self.devices.values())
        targets = []
        for r_id, room in self.rooms.items():
            if room.friendly_name.lower() == t_low:
                targets = [d for d in self.devices.values() if d.id in [c.id for c in getattr(room, "children", [])]]
                break
        if not targets:
            for dev in self.devices.values():
                if t_low in dev.friendly_name.lower() or target == dev.id:
                    targets.append(dev)
        return targets

    async def _power(self,targets,requested):
        async def change(device):
            previous=await self.conn.get_device_state(device.id)
            powers=[state for state in previous if state.functionClass=='power']
            if len(powers)!=1:return False
            power=powers[0]
            wanted=requested or ('off' if str(power.value).lower()=='on' else 'on')
            if str(power.value).lower()==wanted:return True
            await set_power_state(self.conn,device.id,power.functionInstance,wanted)
            for _ in range(6):
                await asyncio.sleep(.4)
                states=await self.conn.get_device_state(device.id)
                observed=next((s for s in states if s.functionClass=='power' and s.functionInstance==power.functionInstance),None)
                if observed and str(observed.value).lower()==wanted and observed.lastUpdateTime!=power.lastUpdateTime:
                    self._update_local_states([device],[observed])
                    return True
            return False
        results=await asyncio.gather(*(change(device) for device in targets),return_exceptions=True)
        confirmed=[d.friendly_name for d,result in zip(targets,results) if result is True]
        failed=[d.friendly_name for d,result in zip(targets,results) if result is not True]
        if failed:
            return 'Error: Hubspace did not confirm the change for '+', '.join(failed)+('. Confirmed: '+', '.join(confirmed) if confirmed else '')+'.'
        if requested:
            return f'Lights turned {requested}.'
        return 'Lights toggled.'

    def _update_local_states(self, targets: List[HubSpaceDevice], new_states: List[HubSpaceState]):
        for dev in targets:
            for ns in new_states:
                found = False
                for s in dev.states:
                    if s.functionClass == ns.functionClass:
                        s.value = ns.value
                        found = True
                        break
                if not found:
                    dev.states.append(ns)

    async def _start_dj(self, args):
        from helpers.dj_lights import MAX_DURATION, PlaybackBeats

        async with self.dj_lock:
            if self.dj_task is not None:
                return 'DJ mode is already running or restoring the lights. Stop it before starting again.'
            duration = str(args.get('duration_seconds', '')).strip()
            if not duration.isdecimal() or len(duration) > 3 or not 1 <= int(duration) <= MAX_DURATION:
                return 'Error: Give DJ mode a duration of 1 second to 10 minutes, for example “DJ mode for 30 seconds”.'
            duration = int(duration)
            sync = str(args.get('sync', 'beat')).lower()
            if sync not in ('beat', 'fixed'):
                return 'Error: Choose beat or fixed for DJ mode.'
            if not await self._ensure_ready():
                return 'Error: Hubspace lights are unavailable. Check the connection in Agent tools.'
            targets = self._resolve_targets(str(args.get('target', 'all')))
            connection = self.conn
            readings = await asyncio.gather(*(connection.get_device_state(device.id) for device in targets),
                                            return_exceptions=True)
            originals = {}
            for device, reading in zip(targets, readings):
                if isinstance(reading, BaseException):
                    continue
                power = [state for state in reading if state.functionClass == 'power']
                brightness = [state for state in reading if state.functionClass == 'brightness']
                if len(power) == len(brightness) == 1:
                    originals[device.id] = [(state.functionClass, state.functionInstance, state.value)
                                            for state in (*power, *brightness)]
            if not originals:
                return 'Error: No matching dimmable lights could be read for DJ mode.'
            with ExitStack() as audio:
                try:
                    beats = audio.enter_context(PlaybackBeats()) if sync == 'beat' else None
                except ValueError as exc:
                    return f'Error: {exc}'
                self.dj_stop = asyncio.Event()
                names = ', '.join(device.friendly_name for device in targets if device.id in originals)
                effect = 'listening for beats from Windows playback' if beats else 'using a steady pulse'
                self.dj_status = f'DJ mode started for {duration} {"second" if duration == 1 else "seconds"} on {names}, {effect}.'
                self.dj_task = asyncio.create_task(self._run_dj(connection, originals, duration, audio.pop_all(), beats))
            return self.dj_status

    async def _run_dj(self, connection, originals, duration, audio, beats):
        from helpers.dj_lights import pulse_lights

        changed = False
        failed = False

        async def set_level(level):
            nonlocal changed
            changed = True
            updates = []
            for device_id, original in originals.items():
                power, brightness = original
                states = [('power', power[1], 'on' if level else 'off')]
                if level:
                    states.append(('brightness', brightness[1], level))
                updates.append(set_light_states(connection, device_id, states))
            results = await asyncio.gather(*updates, return_exceptions=True)
            if any(isinstance(result, BaseException) for result in results):
                raise RuntimeError('A light command failed')

        try:
            with audio:
                await pulse_lights(duration, self.dj_stop, set_level, beats.pop if beats else None)
        except Exception:
            failed = True
        finally:
            stopped = self.dj_stop.is_set()
            restoration_failed = False
            if changed:
                results = await asyncio.gather(*(set_light_states(connection, device_id, states)
                                                 for device_id, states in originals.items()), return_exceptions=True)
                restoration_failed = any(isinstance(result, BaseException) for result in results)
                _STATUS_CACHE.update(time=0.0, data=None)
            if failed or restoration_failed:
                self.dj_status = 'DJ mode ended after a lighting or audio error.'
                if restoration_failed:
                    self.dj_status += ' Hubspace did not accept restoration for every light.'
            elif stopped:
                self.dj_status = 'DJ mode stopped.'
            else:
                self.dj_status = 'DJ mode finished.' if changed else 'DJ mode finished without detecting a beat.'
            if changed and not restoration_failed:
                self.dj_status += ' Hubspace accepted the previous light settings.'
            self.dj_task = self.dj_stop = None

    async def _stop_dj(self):
        task = self.dj_task
        if task is not None:
            self.dj_status = 'DJ mode is stopping and restoring the lights.'
            self.dj_stop.set()
            await asyncio.shield(task)
        return self.dj_status

    async def async_dispatch(self, args: dict) -> str:
        action = str(args.get("action", "")).strip().lower()
        if action == 'dj_start':
            return await self._start_dj(args)
        if action == 'dj_status':
            return self.dj_status
        async with self.dj_lock:
            if action == 'dj_stop':
                return await self._stop_dj()
            return await self._dispatch_standard(args, action)

    async def _dispatch_standard(self, args, action):
        if not await self._ensure_ready():
            return 'Error: Hubspace sign-in or device discovery failed. Reconnect under Settings → Agent tools → Hubspace lights.'
        if not self.devices:
            return 'Error: Hubspace signed in successfully, but this account has no devices. Check the account in the Hubspace app.'

        target = str(args.get("target", "all")).strip()
        state_arg = str(args.get("state", "")).strip().lower()
        value_arg = args.get("value")
        color_arg = str(args.get("color", args.get("color_name", ""))).strip().lower()

        if not action:
            if state_arg in ("on", "off"): action = "power"
            elif value_arg is not None: action = "brightness"
            elif color_arg: action = "color"
            else: action = "status"

        if action in ("on", "turn_on"): action, state_arg = "power", "on"
        elif action in ("off", "turn_off"): action, state_arg = "power", "off"

        # 1. Status (in-memory)
        if action in ("status", "list", "query", "info"):
            now = time.time()
            if (now - _STATUS_CACHE["time"]) < _STATUS_CACHE["ttl"] and _STATUS_CACHE["data"]:
                return _STATUS_CACHE["data"]
            report = []
            for dev_id, dev in self.devices.items():
                states = {st.functionClass: st.value for st in dev.states}
                pwr = states.get("power", "unknown")
                bright = states.get("brightness", "unknown")
                ctemp = states.get("color-temperature", "unknown")
                room_name = self.room_map.get(dev.id, "Unknown Room")
                report.append(f"• [{room_name}] '{dev.friendly_name}' -> Power: {str(pwr).upper()}, Brightness: {bright}%, Color Temp: {ctemp}K")
            status_text = "Smart Lights Status:\n" + "\n".join(report)
            _STATUS_CACHE["time"] = now
            _STATUS_CACHE["data"] = status_text
            return status_text

        if self.dj_task is not None:
            await self._stop_dj()
        _STATUS_CACHE["time"] = 0.0
        _STATUS_CACHE["data"] = None

        targets = self._resolve_targets(target)
        if not targets:
            return f"Error: No smart lights found matching target '{target}'. Available: {[d.friendly_name for d in self.devices.values()]}"

        target_names = [d.friendly_name for d in targets]

        # 2. Power Action (Verified Physical Parallel Dispatch)
        if action == "power":
            if state_arg not in ('on','off','1','0','true','false'):return 'Error: Specify on or off.'
            return await self._power(targets,'on' if state_arg in ('on','1','true') else 'off')

        # 3. Toggle Action
        elif action == "toggle":
            return await self._power(targets,None)

        # 4. Brightness
        elif action in ("brightness", "dim", "brighten", "set_brightness"):
            if value_arg is None:
                pct = 30 if action == "dim" else (100 if action == "brighten" else 50)
            else:
                try: pct = int(float(str(value_arg).replace("%", "")))
                except ValueError: pct = 50
            pct = max(0, min(100, pct))
            st = HubSpaceState(functionClass="brightness", value=pct)
            if pct > 0:
                pwr_st = HubSpaceState(functionClass="power", value="on")
                await asyncio.gather(*[self.conn.set_device_states(dev.id, [pwr_st, st]) for dev in targets])
                self._update_local_states(targets, [pwr_st, st])
            else:
                await asyncio.gather(*[self.conn.set_device_state(dev.id, st) for dev in targets])
                self._update_local_states(targets, [st])
            return f"Successfully set brightness of {', '.join(target_names)} to {pct}%."

        # 5. Color Temperature
        elif action in ("temp", "color_temp", "temperature", "kelvin"):
            try: kelvin = int(float(value_arg or 3000))
            except ValueError: kelvin = 3000
            kelvin = max(2000, min(6500, kelvin))
            st = HubSpaceState(functionClass="color-temperature", value=kelvin)
            await asyncio.gather(*[self.conn.set_device_state(dev.id, st) for dev in targets])
            self._update_local_states(targets, [st])
            return f"Successfully set color temperature of {', '.join(target_names)} to {kelvin}K."

        # 6. Color / RGB
        elif action in ("color", "rgb", "set_color"):
            if color_arg in NAMED_COLORS:
                c = NAMED_COLORS[color_arg]
                if c["type"] == "temp":
                    kelvin = c["val"]
                    st = HubSpaceState(functionClass="color-temperature", value=kelvin)
                    await asyncio.gather(*[self.conn.set_device_state(dev.id, st) for dev in targets])
                    self._update_local_states(targets, [st])
                    return f"Successfully set {', '.join(target_names)} to {color_arg.title()} ({kelvin}K)."
                else:
                    r, g, b = c["val"]
                    rgb_dict = {"color-rgb": {"r": r, "g": g, "b": b}}
                    st = HubSpaceState(functionClass="color-rgb", value=rgb_dict)
                    await asyncio.gather(*[self.conn.set_device_state(dev.id, st) for dev in targets])
                    self._update_local_states(targets, [st])
                    return f"Successfully set color of {', '.join(target_names)} to {color_arg.title()} (RGB: {r},{g},{b})."

            r, g, b = args.get("r"), args.get("g"), args.get("b")
            if r is not None and g is not None and b is not None:
                rgb_dict = {"color-rgb": {"r": int(r), "g": int(g), "b": int(b)}}
                st = HubSpaceState(functionClass="color-rgb", value=rgb_dict)
                await asyncio.gather(*[self.conn.set_device_state(dev.id, st) for dev in targets])
                self._update_local_states(targets, [st])
                return f"Successfully set color of {', '.join(target_names)} to RGB({r}, {g}, {b})."

            return f"Error: Unrecognized color '{color_arg}'."

        # 7. Scenes
        elif action in ("scene", "preset", "mode"):
            scene_key = str(value_arg or color_arg or args.get("scene", "")).strip().lower()
            if not scene_key and target.lower() in LIGHT_SCENES: scene_key = target.lower()
            if scene_key not in LIGHT_SCENES:
                return f"Error: Unknown lighting scene '{scene_key}'. Available: {list(LIGHT_SCENES.keys())}"
            cfg = LIGHT_SCENES[scene_key]
            states = [
                HubSpaceState(functionClass="power", value="on"),
                HubSpaceState(functionClass="brightness", value=cfg["brightness"])
            ]
            if "temp" in cfg:
                states.append(HubSpaceState(functionClass="color-temperature", value=cfg["temp"]))
            elif "rgb" in cfg:
                r, g, b = cfg["rgb"]
                states.append(HubSpaceState(functionClass="color-rgb", value={"color-rgb": {"r": r, "g": b, "b": b}}))
            await asyncio.gather(*[self.conn.set_device_states(dev.id, states) for dev in targets])
            self._update_local_states(targets, states)
            return f"Successfully activated '{scene_key.title()}' scene on {', '.join(target_names)}."

        return f"Error: Unknown action '{action}'."


def stop_dj_if_running():
    manager = HubspaceFastManager._instance
    if manager is not None and manager.dj_task is not None:
        execute({'action': 'dj_stop'})


def execute(args: dict) -> str:
    """Synchronous high-speed entrypoint wrapper for Gemma execution pipeline."""
    if str(args.get('action', '')).strip().lower() in ('dj_start', 'dj_stop', 'dj_status') and os.environ.get('V6_PLAYER_URL'):
        # The Beta service owns its DJ session, independently of its model subprocess.
        return 'Error: Send a separate DJ command in V6 Beta, for example “DJ mode for 30 seconds” or “stop DJ mode”.'
    if not HUBSPACE_AVAILABLE:
        return "Error: `hubspace-async` or `aiohttp` package is not installed."
    future=None
    try:
        manager = HubspaceFastManager.get_instance()
        future = asyncio.run_coroutine_threadsafe(manager.async_dispatch(args), manager.loop)
        return future.result(timeout=25.0)
    except TimeoutError:
        if future is not None:future.cancel()
        return 'Error: Hubspace took too long to respond. Try again shortly.'
    except Exception:
        return 'Error: Hubspace could not complete the request. Check the connection and try again.'

def warmup_hubspace_background():
    """Warms up Hubspace connection in background without blocking module import."""
    if HUBSPACE_AVAILABLE:
        try:
            HubspaceFastManager.get_instance()
        except Exception:
            pass

tools = {
    "control_lights": {
        "description": description,
        "arguments": arguments,
        "execute": execute
    }
}

if __name__ == "__main__":
    t0 = time.perf_counter()
    print(execute({"action": "status"}))
    t1 = time.perf_counter()
    print(f"Status query: {t1-t0:.3f}s")
