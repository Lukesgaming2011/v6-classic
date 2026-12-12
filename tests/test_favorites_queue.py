import json
import sys
from pathlib import Path
import unittest
from unittest.mock import patch, Mock
from urllib.parse import urlparse, parse_qs
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from helpers import favorites_queue as queue, subsonic_api


class FavoritesQueueTests(unittest.TestCase):
    def setUp(self):
        self.starred = patch.object(subsonic_api, "get_starred_songs", return_value=[{"id": "one"}, {"id": "two"}, {"id": "one"}])
        self.config = patch.object(subsonic_api, "_parse_config", return_value=("https://fixture.invalid", "Luke", "server"))
        self.starred.start(); self.config.start()
        self.addCleanup(self.starred.stop); self.addCleanup(self.config.stop)

    def test_creates_all_favorites_without_touching_personal_playlist(self):
        with patch.object(subsonic_api, "_api_get", side_effect=[
                {"status": "ok", "playlists": {"playlist": [{"id": "personal", "name": queue.NAME, "owner": "Luke"}]}},
                {"status": "ok", "playlist": {"id": "managed"}}, {"status": "ok"}]) as api:
            self.assertEqual(queue.sync_playlist(), ("managed", 2))
            self.assertEqual(api.call_args_list[1].args, ("", "createPlaylist", {"songId": ["one", "two"], "name": queue.NAME}))
            self.assertEqual(api.call_args_list[2].args[2]["public"], "false")

    def test_existing_managed_playlist_updated_in_full(self):
        with patch.object(subsonic_api, "_api_get", side_effect=[
                {"status": "ok", "playlists": {"playlist": [{"id": "managed", "name": queue.NAME, "comment": queue.MARKER, "owner": "Luke"}]}},
                {"status": "ok", "playlist": {"entry": [{"id": "old"}]}},
                {"status": "ok", "playlist": {"id": "managed"}}, {"status": "ok"}]) as api:
            self.assertEqual(queue.sync_playlist(), ("managed", 2))
            self.assertEqual(api.call_args_list[2].args[2], {"playlistId": "managed", "songId": ["one", "two"]})

    def test_unchanged_playlist_avoids_write(self):
        with patch.object(subsonic_api, "_api_get", side_effect=[
                {"status": "ok", "playlists": {"playlist": [{"id": "managed", "name": queue.NAME, "comment": queue.MARKER, "owner": "Luke"}]}},
                {"status": "ok", "playlist": {"entry": [{"id": "one"}, {"id": "two"}]}}]) as api:
            self.assertEqual(queue.sync_playlist(), ("managed", 2))
            self.assertEqual(api.call_count, 2)

    def test_empty_favorites_and_read_error_fail_without_writes(self):
        with patch.object(subsonic_api, "get_starred_songs", return_value=[]), patch.object(subsonic_api, "_api_get") as api:
            with self.assertRaises(RuntimeError): queue.sync_playlist()
            api.assert_not_called()
        with patch.object(subsonic_api, "_api_get", return_value={"status": "error"}) as api:
            with self.assertRaises(RuntimeError): queue.sync_playlist()
            api.assert_called_once_with("", "getPlaylists")

    def test_song_ids_encoded_as_repeated_parameters(self):
        response = Mock(); response.read.return_value = json.dumps({"subsonic-response": {"status": "ok"}}).encode()
        with patch.object(subsonic_api, "_read_credential", return_value="fixture"), patch.object(subsonic_api.urllib.request, "urlopen", return_value=response) as request:
            subsonic_api._api_get("", "createPlaylist", {"name": "Favorites", "songId": ["one", "two"]})
            query = parse_qs(urlparse(request.call_args.args[0]).query)
            self.assertEqual(query["songId"], ["one", "two"])

if __name__ == "__main__": unittest.main()
