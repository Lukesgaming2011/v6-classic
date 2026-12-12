"""Local settings shared by Beta and its model API process."""
import ast
import json
import os
from pathlib import Path
from uuid import uuid4

from helpers.persistent_lock import PersistentLock

ROOT = Path(__file__).resolve().parents[1]
LIMITED_TOOLS = frozenset({'calculate', 'get_weather', 'web_search'})
ACCESS_MODES = frozenset({'chat', 'limited', 'full'})


def data_root():
    return Path(os.environ.get("V6_AGENT_DATA_ROOT") or ROOT / "data/beta")


def native_catalog():
    """Read tool declarations without importing desktop or hardware integrations."""
    catalog = {}
    for path in sorted((ROOT / "tools").glob("*.py")):
        if path.name.startswith("__"):
            continue
        try:
            body = ast.parse(path.read_text(encoding="utf-8-sig")).body
        except (OSError, SyntaxError, UnicodeError):
            continue
        values = {target.id: stmt.value for stmt in body if isinstance(stmt, ast.Assign)
                  for target in stmt.targets if isinstance(target, ast.Name)}

        def string(node, fallback=""):
            if isinstance(node, ast.Name):
                node = values.get(node.id)
            return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else fallback

        if isinstance(values.get("tools"), ast.Dict):
            for key, spec in zip(values["tools"].keys, values["tools"].values):
                if isinstance(spec, ast.Dict) and string(key):
                    fields = {string(k): v for k, v in zip(spec.keys, spec.values)}
                    if "execute" in fields:
                        catalog[string(key)] = string(fields.get("description"))
        elif any(isinstance(stmt, ast.FunctionDef) and stmt.name == "execute" for stmt in body):
            catalog[string(values.get("name"), path.stem)] = string(values.get("description"))
    return catalog


class AgentSettings:
    def __init__(self, root):
        self.path = Path(root) / "agent-tools.json"
        self.access_path = self.path.with_name("agent-access.json")

    def access(self):
        try:
            value = json.loads(self.access_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return 'full'
        return value if isinstance(value,str) and value in ACCESS_MODES else 'chat'

    def set_access(self, value):
        if value not in ACCESS_MODES:
            raise ValueError('Unknown agent access mode.')
        with PersistentLock(self.access_path.with_suffix(".lock")):
            temp = self.access_path.with_suffix(f".{uuid4().hex}.tmp")
            try:
                temp.write_text(json.dumps(value),encoding='utf-8')
                temp.replace(self.access_path)
            finally:
                temp.unlink(missing_ok=True)

    def allows(self, name, access=None):
        access = self.access() if access is None else access
        return access == 'full' or (access == 'limited' and name in LIMITED_TOOLS)

    def disabled(self, *, configured_only=False):
        try:
            values = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            values = []
        if not isinstance(values, list) or not all(isinstance(name, str) for name in values):
            raise ValueError("Agent tool settings are invalid.")
        access = self.access() if not configured_only else 'full'
        restricted = set() if access == 'full' else {
            name for name in {*native_catalog(), 'nas_library', 'project_scratchpad', 'sandbox_tools', 'media_menu'}
            if not self.allows(name, access)
        }
        return set(values) | restricted

    def set(self, name, enabled):
        with PersistentLock(self.path.with_suffix(".lock")):
            disabled = self.disabled(configured_only=True)
            (disabled.discard if enabled else disabled.add)(name)
            temp = self.path.with_suffix(f".{uuid4().hex}.tmp")
            try:
                temp.write_text(json.dumps(sorted(disabled)), encoding="utf-8")
                temp.replace(self.path)
            finally:
                temp.unlink(missing_ok=True)
