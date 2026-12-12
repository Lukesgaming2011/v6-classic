import importlib.util,pathlib,sys,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(__import__("pathlib").Path(__file__).resolve().parents[1]))
spec=importlib.util.spec_from_file_location('coding_headers_executor',ROOT/'helpers/tool_executor.py')
T=importlib.util.module_from_spec(spec);spec.loader.exec_module(T)
REG={'file_management':{'arguments':'action: read|edit|write\npath: File\nsearch: Old text\nreplace: New text\ncontent: Contents'}}
class Headers(unittest.TestCase):
 def test_inline_edit_preserves_multiline(self):
  calls=T.find_and_execute_tool_calls('<<TOOL:file_management:edit>>\npath: app.py\nsearch: def add(a,b):\n    return a-b\nreplace: def add(a,b):\n    return a+b\n<<END_TOOL>>',REG)
  self.assertEqual(calls[0][1]['action'],'edit');self.assertEqual(calls[0][1]['search'],'def add(a,b):\n    return a-b')
 def test_standard_header(self):
  self.assertEqual(T.find_and_execute_tool_calls('<<TOOL:file_management>>\naction: edit\npath: app.py\nsearch: old\nreplace: new\n<<END_TOOL>>',REG)[0][1]['action'],'edit')
 def test_body_action_takes_precedence(self):
  self.assertEqual(T.find_and_execute_tool_calls('<<TOOL:file_management:write>>\naction: read\npath: app.py\n<<END_TOOL>>',REG)[0][1]['action'],'read')
 def test_multiple_calls(self):
  calls=T.find_and_execute_tool_calls('<<TOOL:file_management:read>>\npath: app.py\n<<END_TOOL>>\n<<TOOL:file_management:write>>\npath: new.py\ncontent: x=1\n<<END_TOOL>>',REG)
  self.assertEqual([a['action'] for _,a in calls],['read','write'])
 def test_python_type_annotations_and_dicts_inside_code_preserved(self):
  code=('from dataclasses import dataclass\n\n@dataclass\nclass Cfg:\n'
        '    path: str = "config.json"\n    action: str = "load"\n'
        '    state: bool = True\n    value: int = 42\n\n'
        'path: str = "module_default.py"\ndef run():\n    return {"action": "ok", "state": "on"}')
  raw=f'<<TOOL:file_management>>\naction: write\npath: helpers/cfg.py\ncontent:\n{code}\n<<END_TOOL>>'
  calls=T.find_and_execute_tool_calls(raw,REG)
  self.assertEqual(len(calls),1)
  self.assertEqual(calls[0][1]['action'],'write')
  self.assertEqual(calls[0][1]['path'],'helpers/cfg.py')
  self.assertEqual(calls[0][1]['content'],code)
 def test_newline_indented_search_replace_preserves_first_line_indent(self):
  raw=('<<TOOL:file_management:edit>>\npath: app.py\nsearch:\n'
       '    def compute(self, value: int = 1):\n        state: dict = {"a": value}\n        return state\n'
       'replace:\n'
       '    def compute(self, value: int = 2):\n        state: dict = {"a": value * 2}\n        return state\n'
       '<<END_TOOL>>')
  calls=T.find_and_execute_tool_calls(raw,REG)
  self.assertEqual(calls[0][1]['search'],'    def compute(self, value: int = 1):\n        state: dict = {"a": value}\n        return state')
  self.assertEqual(calls[0][1]['replace'],'    def compute(self, value: int = 2):\n        state: dict = {"a": value * 2}\n        return state')
if __name__=='__main__':unittest.main()
