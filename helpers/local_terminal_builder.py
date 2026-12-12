"""Build a verified standalone terminal client for explicit local GGUF requests."""
import ast
import os
from pathlib import Path
import re

from helpers.coding_workflow import wants_desktop_file
from helpers.model_context import metadata

ROOT = Path(__file__).resolve().parents[1]
ASSET = re.compile(r'"([^"\r\n]+\.gguf)"', re.I)
MINI_DESKTOP = re.compile(
    r'^(?:(?:can|could|would) you\s+|please\s+)*(?:code|make|build|create|write)\b'
    r'.{0,100}\bmini\s+(?:(?:version|copy)\s+of\s+(?:yourself|v6)|v6|assistant)\b'
    r'.{0,60}\b(?:on|to|in|onto)\s+(?:(?:my|the)\s+)?desktop\b', re.I)


def terminal_request(query):
    if not all(re.search(pattern, query, re.I) for pattern in (
        r'^\s*(?:(?:can|could) you\s+|please\s+)*(?:make|build|create|write)\b',
        r'\bpython\b', r'\b(?:cmd|terminal|command line)\b', r'\b(?:images?|vision)\b',
    )) or not wants_desktop_file(query):
        return None
    paths = [Path(path) for path in ASSET.findall(query)]
    if len(paths) != 2 or not all(path.is_absolute() for path in paths):
        return None
    return tuple(paths)


def mini_terminal_request(query, history, default_model):
    paths = [Path(path) for path in ASSET.findall(query)]
    if MINI_DESKTOP.search(query.strip()):
        if not paths:
            return (default_model, None) if default_model else None
        if len(paths)==1 and paths[0].is_absolute():
            return paths[0], None
        return None
    previous = next((entry['text'] for entry in reversed(history) if entry['role']=='user'), '')
    if MINI_DESKTOP.search(previous.strip()) and len(paths)==1 and paths[0].is_absolute() and re.fullmatch(
            r'\s*(?:(?:can|could|would) you\s+|please\s+)*use\s+"[^"\r\n]+\.gguf"\s*[.!?]?\s*', query, re.I):
        return paths[0], None
    return None


def select_projector(model, requested):
    info = metadata(model)
    dimension = info.get(str(info.get('general.architecture'))+'.embedding_length')
    if not dimension:
        raise ValueError('Could not verify the model embedding size.')

    def matches(path):
        try:
            projector = metadata(path)
            return (projector.get('general.architecture')=='clip' and
                    projector.get('clip.vision.projection_dim')==dimension)
        except (OSError, ValueError):
            return False

    if requested and matches(requested):
        return requested
    siblings = [path for path in model.parent.glob('mmproj*.gguf') if path!=requested and matches(path)]
    if len(siblings)==1:return siblings[0]
    raise ValueError(f'Could not identify one compatible vision projector for the {dimension}-wide model.')


def write_terminal(model, projector, desktop, *, reuse=False):
    for path in (model,projector):
        if path is not None and not path.is_file():raise ValueError(f'Missing local file: {path}')
    chosen = select_projector(model,projector)
    runtime=ROOT/'runtime/mtp/llama-server.exe'
    if not runtime.is_file():raise ValueError('The local llama.cpp runtime is unavailable.')
    source=(ROOT/'helpers/local_terminal_template.txt').read_text(encoding='utf-8')
    replacements={'__V6_MODEL__':model,'__V6_PROJECTOR__':chosen,'__V6_RUNTIME__':runtime}
    source=re.sub(r'__V6_(?:MODEL|PROJECTOR|RUNTIME)__',lambda match:repr(str(replacements[match[0]])),source)
    ast.parse(source)
    data=source.encode('utf-8')
    stem='Gemma Mini Terminal - V6' if 'e2b' in model.stem.casefold() else model.stem+' Terminal - V6'
    for index in range(100):
        path=desktop/(stem+(f' ({index+1})' if index else '')+'.py')
        try:
            stream=path.open('xb')
        except FileExistsError:
            if reuse and path.is_file() and not path.is_symlink() and path.read_bytes()==data:
                return path,chosen
            continue
        try:
            with stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if path.read_bytes()!=data:raise OSError('Desktop file read-back did not match.')
        except OSError:
            path.unlink(missing_ok=True)
            raise
        return path,chosen
    raise ValueError('There are no unused Desktop filenames for this script.')
