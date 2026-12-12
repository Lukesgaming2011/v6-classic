import json
import tempfile
from pathlib import Path
import unittest
from helpers.artifact_evidence import feedback
from tools.file_management import execute_manage_files


class EvidenceTests(unittest.TestCase):
    def test_hello_claim_without_any_write_is_withheld(self):
        text='I have successfully created the night image at C:\\Users\\example\\Downloads\\night_scene_version.png'
        self.assertIn('No file-changing action',feedback(text,{},False))

    def test_exact_missing_output_cannot_be_confirmed_from_a_listing(self):
        calls=[]
        def runner(name,args):calls.append((name,args));return json.dumps(dict(status='success',exists=False,kind='missing'))
        result=feedback('I verified the image is located at C:\\Users\\example\\Downloads\\night_scene_version.png',{},True,runner)
        self.assertIn('not found',result);self.assertEqual(calls[0][1]['action'],'stat')
        self.assertTrue(calls[0][1]['path'].endswith('night_scene_version.png'))

    def test_real_file_observation_and_honest_failure_are_allowed(self):
        path='C:\\example\\out.txt'
        self.assertEqual(feedback('I have saved '+path,{path.lower():'actual readback'},True),'')
        self.assertEqual(feedback('I could not create '+path,{},False),'')

    def test_stat_handles_binary_and_missing_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'output.png';path.write_bytes(b'\x00\xff\x80')
            result=json.loads(execute_manage_files(dict(action='stat',path=str(path))))
            self.assertTrue(result['exists']);self.assertEqual(result['kind'],'file');self.assertEqual(result['size'],3)
            missing=json.loads(execute_manage_files(dict(action='stat',path=str(path.with_name('missing.png')))))
            self.assertFalse(missing['exists']);self.assertEqual(missing['kind'],'missing')

    def test_runtime_guard_blocks_the_system_monitor_only_success_pattern(self):
        from helpers.action_observation import ActionObservationGuard
        guard=ActionObservationGuard({'file_management':{},'system_monitor':{}})
        guard.install([{'role':'user','content':'yes'}])
        guard.observe([('system_monitor',{})],['System is running normally.'],lambda *args:'unused')
        result=guard.completion_feedback('I have successfully created C:\\Users\\example\\Downloads\\night_scene_version.png')
        self.assertIn('No file-changing action',result)
