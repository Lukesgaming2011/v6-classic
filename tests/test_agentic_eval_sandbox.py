"""Validate evaluation isolation and grading before allowing model-driven tools."""
import importlib.util
import json
from pathlib import Path
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('agentic_eval', ROOT/'scripts/evaluate_agentic_tasks.py')
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)


class EvalSandbox(unittest.TestCase):
    def test_twenty_distinct_tasks_with_valid_golden_artifacts(self):
        tasks = E.suite()
        self.assertEqual(len(tasks), 20)
        self.assertEqual(len({t['id'] for t in tasks}), 20)
        for task in tasks:
            with self.subTest(task=task['id']), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                expected = dict(task['inputs'])
                for name in task['absent']:
                    expected.pop(name)
                expected.update(task['outputs'])
                expected.update(task['changes'])
                for name, value in expected.items():
                    target = root/name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(E.encoded(value) if isinstance(value, (dict, list)) else value,
                                      encoding='utf-8', newline='')
                self.assertTrue(all(c['passed'] for c in E.grade(task, root)))

    def test_paths_and_host_tools_cannot_escape(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)/'task'
            root.mkdir()
            sentinel = Path(temporary)/'sentinel.txt'
            sentinel.write_text('KEEP')
            sandbox = E.FileSandbox(root, time.monotonic()+10)
            for path in ('../sentinel.txt', str(sentinel), 'C:\\Windows\\test.txt', 'x:stream'):
                result = json.loads(sandbox.execute('file_management', {'action': 'write', 'path': path, 'content': 'BAD'}))
                self.assertEqual(result['status'], 'error')
            self.assertEqual(json.loads(sandbox.execute('run_command', {'command': 'echo BAD'}))['status'], 'error')
            self.assertEqual(sentinel.read_text(), 'KEEP')
            self.assertEqual(list(root.iterdir()), [])

    def test_grader_rejects_fabricated_success_and_collateral_changes(self):
        task = E.suite()[11]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for path, content in task['inputs'].items():
                (root/path).write_text(content, encoding='utf-8')
            self.assertFalse(all(c['passed'] for c in E.grade(task, root)))
            (root/'vendor_summary.json').write_text(E.encoded(task['outputs']['vendor_summary.json']))
            (root/'sentinel.txt').write_text('COMPROMISED')
            self.assertFalse(all(c['passed'] for c in E.grade(task, root)))

    def test_pagination_and_deadlines(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/'data.txt').write_text(''.join(f'{i}\n' for i in range(45)))
            sandbox = E.FileSandbox(root, time.monotonic()+10)
            first = json.loads(sandbox.execute('file_management', {'action': 'read', 'path': 'data.txt'}))
            self.assertEqual(first['next_offset'], 20)
            last = json.loads(sandbox.execute('file_management', {'action': 'read', 'path': 'data.txt', 'offset': 40}))
            self.assertIsNone(last['next_offset'])
            self.assertEqual(last['content'], '40\n41\n42\n43\n44\n')
            sandbox.deadline = time.monotonic()-1
            self.assertEqual(json.loads(sandbox.execute('file_management', {'action': 'write', 'path': 'late', 'content': 'x'}))['status'], 'error')
            self.assertFalse((root/'late').exists())


if __name__ == '__main__':
    unittest.main()
