import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock,patch
from helpers import phone_mirror as mirror


class MirrorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.exe=self.root/'runtime/scrcpy/scrcpy.exe'
        self.exe.parent.mkdir(parents=True);self.exe.touch()
        patch.object(mirror,'ROOT',self.root).start();patch.object(mirror,'_process',None).start()
        patch.object(mirror.time,'sleep').start();self.addCleanup(patch.stopall)

    def test_usb_only_launch_and_repeated_click_does_not_duplicate(self):
        process=Mock();process.poll.return_value=None
        with patch.object(mirror,'usb_device',return_value='usb-fixture'),patch.object(mirror.subprocess,'Popen',return_value=process) as launch:
            self.assertTrue(mirror.execute()['running']);self.assertTrue(mirror.execute()['running'])
        launch.assert_called_once();args=launch.call_args.args[0]
        self.assertEqual(args[:3],[str(self.exe),'--serial','usb-fixture'])
        self.assertIn('--no-audio',args);self.assertEqual(launch.call_args.kwargs['env']['ADB'],str(self.exe.parent/'adb.exe'))

    def test_unplugged_and_failed_launch_are_not_success(self):
        with patch.object(mirror,'usb_device',side_effect=ValueError('USB required')),patch.object(mirror.subprocess,'Popen') as launch:
            self.assertFalse(mirror.execute()['verified']);launch.assert_not_called()
        process=Mock();process.poll.return_value=1
        with patch.object(mirror,'usb_device',return_value='usb-fixture'),patch.object(mirror.subprocess,'Popen',return_value=process):
            self.assertFalse(mirror.execute()['verified'])

    def test_stop_closes_only_our_process_even_after_unplug(self):
        process=Mock();process.poll.return_value=None
        with patch.object(mirror,'_process',process),patch.object(mirror,'usb_device',side_effect=ValueError('unplugged')):
            self.assertTrue(mirror.execute('stop')['verified']);process.terminate.assert_called_once()
        self.assertIsNone(mirror._process)

    def test_usb_detection_does_not_accept_wireless_only(self):
        with patch('tools.control_phone._run_adb',return_value=(1,'no devices',b'')) as adb:
            self.assertFalse(mirror.connected());self.assertEqual(adb.call_args.args[0],['-d','get-serialno'])


if __name__=='__main__':unittest.main()
