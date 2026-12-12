import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import numpy as np

from helpers import dj_lights
from helpers.fast_commands import parse_command
from tools import control_lights


class DjCommands(unittest.TestCase):
    def test_duration_target_and_sync(self):
        self.assertEqual(parse_command('Can you start DJ mode on Bedroom for 2 minutes synced to the music?'),
                         ('control_lights', {'action': 'dj_start', 'target': 'Bedroom', 'sync': 'beat',
                                             'duration_seconds': 120}))
        self.assertEqual(parse_command('DJ mode without beat sync for 15 seconds')[1]['sync'], 'fixed')
        self.assertEqual(parse_command('DJ mode synced to the music beats for 30s')[1]['duration_seconds'], 30)
        self.assertEqual(parse_command('Stop DJ mode'), ('control_lights', {'action': 'dj_stop'}))
        self.assertEqual(parse_command('DJ mode status'), ('control_lights', {'action': 'dj_status'}))
        self.assertIsNone(parse_command('Tell me about DJ mode'))

    def test_bass_onsets_are_detected_without_repeating_steady_audio(self):
        rate, frames = 48_000, 2_048
        detector = dj_lights.BassOnset(rate, frames, 2)
        t = np.arange(frames) / rate
        bass = (12_000 * np.sin(2 * np.pi * 90 * t)).astype('<i2')
        treble = (12_000 * np.sin(2 * np.pi * 1200 * t)).astype('<i2')
        stereo = lambda wave: np.column_stack([wave, -wave]).tobytes()
        silence = bytes(frames * 2 * 2)
        self.assertFalse(detector.feed(silence, 0))
        self.assertFalse(detector.feed(stereo(treble), 0.1))
        self.assertTrue(detector.feed(stereo(bass), 0.2))
        for index in range(1, 19):
            self.assertFalse(detector.feed(stereo(bass), 0.2 + index * 0.045))
        for index in range(1, 19):
            self.assertFalse(detector.feed(silence, 1.1 + index * 0.045))
        self.assertTrue(detector.feed(stereo(bass), 2.0))


class DjLifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_pulses_are_timed_and_quiet_audio_does_not_flash(self):
        set_level = AsyncMock()
        beats = iter([True, False, False, False, False])
        with patch.object(dj_lights, 'PULSE_WIDTH', 0.01):
            await dj_lights.pulse_lights(0.07, asyncio.Event(), set_level, lambda: next(beats, False))
            self.assertEqual([call.args[0] for call in set_level.await_args_list], [100, 0])
            set_level.reset_mock()
            await dj_lights.pulse_lights(0.04, asyncio.Event(), set_level, lambda: False)
            set_level.assert_not_awaited()

    async def test_stop_restores_each_light_and_invalid_duration_never_connects(self):
        manager = object.__new__(control_lights.HubspaceFastManager)
        manager.dj_lock = asyncio.Lock()
        manager.dj_task = manager.dj_stop = None
        manager._ensure_ready = AsyncMock(return_value=True)
        device = SimpleNamespace(id='lamp', friendly_name='Lamp')
        manager._resolve_targets = lambda target: [device]
        power = SimpleNamespace(functionClass='power', functionInstance='p', value='off')
        brightness = SimpleNamespace(functionClass='brightness', functionInstance='b', value=37)
        manager.conn = SimpleNamespace(get_device_state=AsyncMock(return_value=[power, brightness]))
        stopped_flashing = asyncio.Event()
        writes = []

        async def set_states(connection, device_id, states):
            writes.append(states)
            if states == [('power', 'p', 'off')]:
                stopped_flashing.set()

        self.assertIn('Give DJ mode a duration', await manager.async_dispatch({'action': 'dj_start'}))
        manager._ensure_ready.assert_not_awaited()
        with patch.object(control_lights, 'set_light_states', side_effect=set_states), \
                patch.object(dj_lights, 'PULSE_WIDTH', 0.01):
            command = {'action': 'dj_start', 'duration_seconds': 30, 'sync': 'fixed'}
            self.assertIn('DJ mode started', await manager.async_dispatch(command))
            self.assertIn('already running', await manager.async_dispatch(command))
            await asyncio.wait_for(stopped_flashing.wait(), 1)
            self.assertIn('DJ mode stopped', await manager.async_dispatch({'action': 'dj_stop'}))
        self.assertEqual(writes, [
            [('power', 'p', 'on'), ('brightness', 'b', 100)],
            [('power', 'p', 'off')],
            [('power', 'p', 'off'), ('brightness', 'b', 37)],
        ])
        self.assertIsNone(manager.dj_task)
