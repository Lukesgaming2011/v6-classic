import hashlib
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('generated_layout_test', ROOT / 'helpers/generated_projects.py')
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


class GeneratedProjects(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def save(self, reply, query='Write a Python snake game with a menu'):
        return pathlib.Path(M.save_project(reply, query, self.root))

    def test_readable_name_short_code_manifest_and_readme(self):
        path = self.save('```python\nprint("hi")\n```')
        self.assertEqual(path.name, 'snake_game_menu.py')
        self.assertEqual(path.parent.parent.name, 'snake-game-menu')
        self.assertTrue(path.is_relative_to(self.root / 'generated_projects'))
        manifest = json.loads((path.parent / 'project.json').read_text())
        self.assertEqual(manifest['primary_file'], path.name)
        self.assertEqual(manifest['files'][0]['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertIn('python "snake_game_menu.py"', (path.parent / 'README.md').read_text())

    def test_two_requests_do_not_overwrite_each_other(self):
        a = self.save('```python\nx=1\n```')
        b = self.save('```python\nx=2\n```')
        self.assertNotEqual(a.parent, b.parent)
        self.assertEqual(a.read_text(), 'x=1\n')

    def test_multifile_preserves_relative_imports_assets_tests_and_requirements(self):
        reply = '''```python file=main.py
from helpers import greet
print(greet())
```
```python file=helpers.py
def greet(): return "hi"
```
```json file=assets/settings.json
{"theme": "green"}
```
```python file=tests/test_helpers.py
import unittest
```
```text file=requirements.txt
pygame>=2
```'''
        path = self.save(reply)
        self.assertEqual(path.name, 'main.py')
        self.assertTrue((path.parent / 'helpers.py').exists())
        self.assertTrue((path.parent / 'assets/settings.json').exists())
        self.assertTrue((path.parent / 'tests/test_helpers.py').exists())
        self.assertEqual((path.parent / 'requirements.txt').read_text(), 'pygame>=2\n')
        self.assertIn('from helpers import greet', path.read_text())
        run = subprocess.run([sys.executable, str(path)], cwd=path.parent, capture_output=True, text=True, timeout=5)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), 'hi')

    def test_headings_and_fence_paths_supported(self):
        files, _ = M.extract_files('### `src/main.py`\n```python\nx=1\n```\n```css assets/game.css\nbody {color:green}\n```', 'code')
        self.assertEqual([p for p, _ in files], ['src/main.py', 'assets/game.css'])

    def test_web_project_and_install_commands_ignored(self):
        path = self.save('```html\n<html></html>\n```\n```css\nbody {color:green}\n```\n```bash\npip install something\n```', 'create a website')
        self.assertEqual(path.name, 'index.html')
        self.assertTrue((path.parent / 'styles.css').exists())
        self.assertFalse(list(path.parent.glob('*.sh')))

    def test_invalid_python_saved_whole_as_draft(self):
        path = self.save('```python file=main.py\nx = 1\nprint(\n```')
        self.assertEqual(path.name, 'main.draft.py')
        self.assertIn('print(', path.read_text())
        self.assertFalse((path.parent / 'main.py').exists())
        self.assertTrue(json.loads((path.parent / 'project.json').read_text())['warnings'])

    def test_unsafe_paths_rejected_before_any_files_are_saved(self):
        for name in ['../outside.py', 'C:/outside.py', '/outside.py', 'assets/../../outside.py', 'NUL.py', 'file.py:stream', 'foo./main.py', '_v6/README.md', 'project.json']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.save('```python file=' + name + '\nx=1\n```')
        self.assertFalse((self.root / 'generated_projects').exists())

    def test_duplicate_windows_paths_and_directory_collisions_rejected(self):
        for reply in ['```python file=Main.py\nx=1\n```\n```python file=main.py\nx=2\n```', '```text file=src\nhello\n```\n```python file=src/main.py\nx=1\n```']:
            with self.assertRaises(ValueError):
                self.save(reply)
        self.assertFalse((self.root / 'generated_projects').exists())

    def test_generated_readme_preserved(self):
        path = self.save('```python file=main.py\nx=1\n```\n```markdown file=README.md\n# Original documentation\n```')
        self.assertIn('Original documentation', (path.parent / 'README.md').read_text())
        self.assertTrue((path.parent / '_v6/README.md').exists())

    def test_reply_without_code_does_not_create_empty_projects(self):
        self.assertIsNone(M.save_project('What should I code?', 'code', self.root))
        self.assertFalse((self.root / 'generated_projects').exists())

    def test_prose_with_filename_is_not_used_as_destination(self):
        files, _ = M.extract_files('You can run this with python main.py\n```python\nx=1\n```', 'write a counter')
        self.assertEqual(files[0][0], 'counter.py')


if __name__ == '__main__':
    unittest.main()
