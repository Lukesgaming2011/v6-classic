import unittest
import tempfile
import json
from pathlib import Path
from unittest.mock import patch
from helpers import supersonic_queue as queue


class QueueTests(unittest.TestCase):
    def setUp(self):
        patch.object(queue,'shuffle_enabled',return_value=False).start();self.addCleanup(patch.stopall)
    def test_album_uses_exact_zero_based_id_position_not_track_tag(self):
        album=dict(id='album',song=[dict(id='first',track=9),dict(id='target',track=99),dict(id='last',track=1)])
        for song,index in (('first',0),('target',1),('last',2)):
            with patch.object(queue.subsonic_api,'_api_get',return_value={'album':album}),patch.object(queue.supersonic_app,'command') as command:
                self.assertEqual(queue.play(song,'album'),dict(kind='album',count=3))
                command.assert_called_once_with('-play-album-by-id','-first-track',str(index),track_id='album')

    def test_missing_wrong_ambiguous_and_unavailable_album_keep_exact_song(self):
        albums=[{},dict(id='wrong',song=[dict(id='target'),dict(id='other')]),
                dict(id='album',song=[dict(id='target'),dict(id='target')]),
                dict(id='album',song=[dict(id='other'),dict(id='another')]),
                dict(id='album',song=[dict(id='target')])]
        for album in albums:
            with patch.object(queue.subsonic_api,'_api_get',return_value={'album':album}),patch.object(queue.supersonic_app,'command') as command:
                self.assertEqual(queue.play('target','album')['count'],1)
                command.assert_called_once_with('-play-track-by-id',track_id='target')
        with patch.object(queue.subsonic_api,'_api_get',side_effect=OSError()),patch.object(queue.supersonic_app,'command') as command:
            queue.play('target','album');command.assert_called_once_with('-play-track-by-id',track_id='target')

    def test_play_failure_is_not_retried_or_replaced_with_another_song(self):
        with patch.object(queue.supersonic_app,'command',side_effect=RuntimeError('failed')) as command:
            with self.assertRaises(RuntimeError):queue.play('target')
            self.assertEqual(command.call_count,1)

    def test_shuffle_keeps_exact_song_instead_of_wrong_shuffled_album_index(self):
        album=dict(id='album',song=[dict(id='first'),dict(id='target')])
        with patch.object(queue,'shuffle_enabled',return_value=True),patch.object(queue.subsonic_api,'_api_get',return_value={'album':album}),patch.object(queue.supersonic_app,'command') as command:
            queue.play('target','album');command.assert_called_once_with('-play-track-by-id',track_id='target')

    def test_single_song_skip_uses_exact_album_neighbor_and_verifies_playback(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'queue.json';path.write_text(json.dumps(dict(trackIDs=['old'],serverID='server')))
            before=dict(id='session',source='Supersonic',title='Old',artist='Artist')
            old=dict(ID='old',Name='Old',AlbumID='album');target=dict(id='new',title='New',artist='Artist')
            result=dict(verified=False,state=before)
            with patch.object(queue,'queue_file',return_value=path),patch.object(queue.subsonic_api,'_parse_config',return_value=('url','user','server')),patch.object(queue.subsonic_api,'_api_get',return_value={'album':dict(id='album',song=[dict(id='old'),target])}),patch.object(queue.supersonic_app,'current_track',side_effect=[old,old,dict(ID='new')]),patch.object(queue.supersonic_app,'command') as command,patch.object(queue.time,'sleep'):
                observed=lambda action:{'sessions':[dict(source='Supersonic',playing=True,title='New',artist='Artist')]}
                self.assertTrue(queue.advance_single('next',{'session_id':'session'},result,observed)['verified'])
                command.assert_called_once_with('-play-track-by-id',track_id='new')

    def test_existing_multi_song_queue_never_replaced_by_album_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'queue.json';path.write_text(json.dumps(dict(trackIDs=['old','other'],serverID='server')))
            result=dict(verified=False,state=dict(id='session',source='Supersonic',title='Old'))
            with patch.object(queue,'queue_file',return_value=path),patch.object(queue.supersonic_app,'current_track',return_value=dict(ID='old',Name='Old')),patch.object(queue.supersonic_app,'command') as command:
                self.assertEqual(queue.advance_single('next',{'session_id':'session'},result,lambda x:{}),result);command.assert_not_called()
