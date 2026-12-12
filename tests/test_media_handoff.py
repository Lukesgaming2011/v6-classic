import unittest
from unittest.mock import patch
from helpers import media_handoff as handoff


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.song=dict(status='reported',active=True,song_id='exact-id',title='Track',artist='Artist',
                       position=42,position_observed=True,duration=200)
        self.args=dict(expected_title='Track',expected_artist='Artist')
        self.session=dict(source='Supersonic',app_id='Supersonic.exe',title='Track',artist='Artist',playing=True,position=42)
        self.report=patch.object(handoff.phone_media,'reported_status',return_value=self.song).start()
        self.launch=patch.object(handoff.supersonic_app,'ensure_running').start()
        self.command=patch.object(handoff.supersonic_app,'command').start()
        self.track=patch.object(handoff.supersonic_app,'current_track',return_value={'ID':'exact-id'}).start()
        self.snapshot=patch.object(handoff,'request',return_value={'sessions':[self.session]}).start()
        self.usb=patch.object(handoff,'usb_connected',return_value=True).start()
        self.phone=patch.object(handoff.phone_media,'execute',return_value={'verified':True}).start()
        patch.object(handoff.time,'sleep').start()
        self.addCleanup(patch.stopall)

    def test_exact_id_play_and_seek_then_phone_pause_verified(self):
        def pause(args):
            self.assertEqual(self.command.call_count,2)
            self.assertEqual(args,dict(action='pause',expected_title='Track',expected_artist='Artist'))
            return {'verified':True}
        self.phone.side_effect=pause
        result=handoff.execute(self.args)
        self.assertTrue(result['verified']);self.assertEqual(result['app_id'],'Supersonic.exe')
        self.assertEqual(self.command.call_args_list[0].kwargs,{'track_id':'exact-id'})
        self.assertEqual(self.command.call_args_list[1].args,('-seek-to','42.0'))
        self.phone.assert_called_once();self.assertTrue(result['phone_paused'])
        self.assertIn('Phone paused',result['note'])

    def test_disconnected_or_unverified_pause_is_partial_not_full_success(self):
        self.usb.return_value=False
        result=handoff.execute(self.args)
        self.assertTrue(result['playback_verified']);self.assertFalse(result['verified']);self.assertFalse(result['phone_paused'])
        self.phone.assert_not_called()
        self.usb.return_value=True;self.phone.return_value={'verified':False}
        result=handoff.execute(self.args)
        self.assertFalse(result['verified']);self.assertEqual(result['status'],'partial')

    def test_cold_start_retries_only_readiness_reads(self):
        self.track.side_effect=[RuntimeError('starting'),{'ID':'old'},{'ID':'exact-id'},{'ID':'exact-id'},{'ID':'exact-id'}]
        self.assertTrue(handoff.execute(self.args)['verified'])
        self.assertEqual(self.command.call_count,2)

    def test_empty_queue_does_not_block_loading_requested_song(self):
        self.track.side_effect=[RuntimeError('nothing playing')]*3+[{'ID':'exact-id'}]*3
        self.assertTrue(handoff.execute(self.args)['verified'])
        self.assertEqual(self.command.call_count,2)

    def test_changed_title_artist_id_and_missing_song_do_not_play(self):
        for change in ({'title':'Other'},{'artist':'Other'},{'song_id':''},{'active':False},{'status':'error'}):
            with self.subTest(change=change):
                self.report.return_value=dict(self.song,**change)
                self.assertFalse(handoff.execute(self.args)['verified'])
                self.command.assert_not_called()
        self.report.side_effect=[self.song,dict(self.song,song_id='changed')]
        self.assertFalse(handoff.execute(self.args)['verified']);self.command.assert_not_called()

    def test_wrong_desktop_track_or_paused_never_seeks(self):
        self.track.return_value={'ID':'wrong'}
        self.assertFalse(handoff.execute(self.args)['verified']);self.assertEqual(self.command.call_count,1)
        self.phone.assert_not_called()
        self.command.reset_mock();self.track.return_value={'ID':'exact-id'};self.session['playing']=False
        self.assertFalse(handoff.execute(self.args)['verified']);self.assertEqual(self.command.call_count,1)

    def test_seek_not_observed_and_seek_failure_are_not_completion(self):
        self.session['position']=0
        self.assertFalse(handoff.execute(self.args)['verified'])
        self.phone.assert_not_called()
        self.command.side_effect=[None,RuntimeError('http://secret-user:secret@server')]
        result=handoff.execute(self.args)
        self.assertFalse(result['verified']);self.assertNotIn('secret',str(result))

    def test_unknown_position_is_honest_partial_playback(self):
        self.song['position_observed']=False
        result=handoff.execute(self.args)
        self.assertFalse(result['verified']);self.assertTrue(result['playback_verified'])
        self.assertEqual(self.command.call_count,1)

    def test_track_changed_during_startup_is_not_sought(self):
        self.report.side_effect=[self.song,self.song,dict(self.song,title='Other')]
        self.assertFalse(handoff.execute(self.args)['verified']);self.assertEqual(self.command.call_count,1)

    def test_concurrent_requests_do_not_launch_twice(self):
        handoff._lock.acquire()
        try:self.assertFalse(handoff.execute(self.args)['verified'])
        finally:handoff._lock.release()
        self.command.assert_not_called()


if __name__=='__main__':unittest.main()
