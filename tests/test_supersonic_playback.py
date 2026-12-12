import sys
from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import play_music
from helpers import supersonic_app


class SupersonicPlaybackTests(unittest.TestCase):
    def test_resume_uses_existing_desktop_track(self):
        with patch.object(supersonic_app, "ensure_running") as launch, patch.object(supersonic_app, "current_track", return_value={"ID": "existing", "Name": "Track"}), patch.object(supersonic_app, "command") as command:
            self.assertIn("Supersonic", play_music.execute({"action": "resume"}))
            command.assert_called_once_with("-play")

    def test_generic_play_loads_entire_favorites_playlist(self):
        with patch.object(supersonic_app, "ensure_running"), patch.object(play_music.favorites_queue, "sync_playlist", return_value=("favorites-id", 88)), patch.object(supersonic_app, "command") as command:
            self.assertIn("88 songs", play_music.execute({"action": "play"}))
            command.assert_called_once_with("-shuffle", "-play-playlist-by-id", track_id="favorites-id", show=True)

    def test_favorites_are_selected_and_not_false_queue_claims(self):
        with patch.object(supersonic_app, "ensure_running"), patch.object(play_music.favorites_queue, "sync_playlist", return_value=("favorites-id", 88)), patch.object(supersonic_app, "command") as command:
            reply = play_music.execute({"action": "play", "target": "favorites"})
            self.assertNotIn("queued", reply.lower())
            command.assert_called_once_with("-shuffle", "-play-playlist-by-id", track_id="favorites-id", show=True)

    def test_favorites_sync_failure_does_not_replace_queue(self):
        with patch.object(supersonic_app, "ensure_running"), patch.object(play_music.favorites_queue, "sync_playlist", side_effect=RuntimeError("Server offline")), patch.object(supersonic_app, "command") as command:
            self.assertIn("Error:", play_music.execute({"action": "play"}))
            command.assert_not_called()

    def test_pause_is_explicit_and_failure_never_falls_back(self):
        with patch.object(supersonic_app, "command", side_effect=RuntimeError("unavailable")) as command:
            self.assertIn("Error:", play_music.execute({"action": "pause"}))
            command.assert_called_once_with("-pause")

    def test_cli_ids_use_stdin_and_timeout_never_retries(self):
        with patch.object(supersonic_app, "ensure_running"), patch.object(supersonic_app, "executable", return_value="Supersonic.exe"), patch.object(supersonic_app.subprocess, "run", return_value=Mock(returncode=0, stdout="", stderr="")) as run:
            supersonic_app.command("-play-track-by-id", track_id="id with spaces", show=True)
            self.assertEqual(run.call_args_list[0].args[0], ["Supersonic.exe", "-show"])
            self.assertEqual(run.call_args.args[0], ["Supersonic.exe", "-play-track-by-id"])
            self.assertEqual(run.call_args.kwargs["input"], "id with spaces")
            self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")
            run.side_effect = subprocess.TimeoutExpired("Supersonic", 6)
            with self.assertRaises(subprocess.TimeoutExpired): supersonic_app.command("-pause")
            self.assertEqual(run.call_count, 3)

    def test_app_launch_waits_for_ipc_before_commands(self):
        with patch.object(supersonic_app, "_ready", side_effect=[False, False, True]), patch.object(supersonic_app, "executable", return_value="Supersonic.exe"), patch.object(supersonic_app.subprocess, "Popen") as launch, patch.object(supersonic_app.time, "sleep"):
            supersonic_app.ensure_running()
            launch.assert_called_once()

if __name__ == "__main__": unittest.main()
