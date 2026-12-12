"""Save standalone generated source as isolated, readable project versions."""
import ast
import datetime
import hashlib
import json
import pathlib
import re
import uuid

LANGUAGES = {
    'python': '.py', 'py': '.py', 'javascript': '.js', 'js': '.js',
    'typescript': '.ts', 'ts': '.ts', 'jsx': '.jsx', 'tsx': '.tsx',
    'html': '.html', 'htm': '.html', 'css': '.css', 'json': '.json',
    'yaml': '.yaml', 'yml': '.yml', 'toml': '.toml', 'sql': '.sql',
    'cpp': '.cpp', 'c++': '.cpp', 'c': '.c', 'csharp': '.cs', 'cs': '.cs',
    'rust': '.rs', 'rs': '.rs', 'go': '.go', 'golang': '.go',
    'java': '.java', 'kotlin': '.kt', 'swift': '.swift', 'lua': '.lua',
    'bash': '.sh', 'sh': '.sh', 'powershell': '.ps1', 'ps1': '.ps1',
    'bat': '.bat', 'cmd': '.cmd', 'text': '.txt', 'txt': '.txt',
    'markdown': '.md', 'md': '.md',
}
SOURCE_EXTENSIONS = set(LANGUAGES.values()) - {'.json', '.yaml', '.yml', '.toml', '.txt', '.md'}
RESERVED = {'con', 'prn', 'aux', 'nul', *(f'com{i}' for i in range(10)), *(f'lpt{i}' for i in range(10))}
SKIP_WORDS = set('can could would you u please plz me meh my a an the write create make build code coding simple version of in using with and for to python javascript typescript script program function called named file save it smth something'.split())


def project_name(query):
    named = re.search(r'\b(?:called|named)\s+["\']([^"\']+)["\']', query, re.I)
    source = named.group(1) if named else query
    words = [w for w in re.findall(r'[a-z0-9]+', source.lower()) if w not in SKIP_WORDS]
    name = '-'.join(words[:6])[:60].strip('-') or 'project'
    return 'project-' + name if name in RESERVED else name


def safe_relative(name):
    name = name.strip().replace('\\', '/')
    path = pathlib.PurePosixPath(name)
    if not name or path.is_absolute() or re.match(r'^[a-z]:', name, re.I):
        raise ValueError('Generated file must have a relative project path: ' + name)
    for part in name.split('/'):
        if (not part or part in ('.', '..') or part.endswith((' ', '.'))
                or any(ord(c) < 32 or c in '<>:"|?*' for c in part)
                or part.split('.')[0].casefold() in RESERVED):
            raise ValueError('Unsafe generated filename: ' + name)
    return path.as_posix()


def _filename(header, preceding):
    # Preferred format: ```python file=src/main.py. Also accept common headings.
    named = re.search(r'(?:file|filename|path)\s*=\s*(?:"([^"]+)"|\'([^\']+)\'|([^\s]+))', header, re.I)
    if named:
        return next(g for g in named.groups() if g is not None)
    parts = header.strip().split(maxsplit=1)
    if len(parts) > 1 and re.search(r'\.[a-z0-9]+$', parts[1].strip('`"\''), re.I):
        return parts[1].strip('`"\'')
    line = preceding.rstrip().split('\n')[-1].strip() if preceding.strip() else ''
    if not (line.startswith(('#', '`', '**')) or re.match(r'^(?:file|filename|path)\s*:', line, re.I) or re.fullmatch(r'[a-zA-Z0-9_./\\-]+\.[a-zA-Z0-9]+', line)):
        return None
    line = re.sub(r'^#{1,6}\s*', '', line)
    line = re.sub(r'^(?:file|filename|path)\s*:\s*', '', line, flags=re.I).strip('`* :')
    return line if re.fullmatch(r'[^<>"|?*\r\n]+\.[a-zA-Z0-9]+', line) else None


def extract_files(reply, query):
    pattern = re.compile(r'^[ \t]*```([^\r\n]*)\r?\n(.*?)^[ \t]*```[ \t]*\r?$', re.M | re.S)
    slug = project_name(query).replace('-', '_')
    files, used, unnamed, warnings = [], set(), {}, []
    end = 0
    for match in pattern.finditer(reply):
        header, body = match.groups()
        language = header.strip().split()[0].lower() if header.strip() else ''
        name = _filename(header, reply[end:match.start()])
        end = match.end()
        extension = LANGUAGES.get(language)
        if not body.strip():
            continue
        if name:
            name = safe_relative(name)
        elif language in ('bash', 'sh', 'cmd', 'bat', 'powershell', 'ps1', 'text', 'txt', 'markdown', 'md', 'json', 'yaml', 'yml', 'toml'):
            # Unlabelled installation commands and example data are not source files.
            if not re.search(r'\b(?:shell|bash|powershell|batch)\s+script\b', query, re.I):
                continue
        if not extension and not name:
            if language:
                continue
            try:
                ast.parse(body)
                extension = '.py'
            except SyntaxError:
                extension = '.txt'
        if not name:
            extension = extension or '.txt'
            unnamed[extension] = unnamed.get(extension, 0) + 1
            number = unnamed[extension]
            stem = 'index' if extension == '.html' else ('styles' if extension == '.css' else slug)
            name = stem + (f'_{number}' if number > 1 else '') + extension
        name = safe_relative(name)
        if (name.casefold() in ('project.json', '_v6')
                or name.casefold().startswith(('project.json/', '_v6/', 'readme.md/'))):
            raise ValueError('Reserved project metadata path: ' + name)
        if name.lower().endswith('.py'):
            try:
                ast.parse(body)
            except SyntaxError as exc:
                original = name
                name = name[:-3] + '.draft.py'
                warnings.append(f'{original}: invalid Python saved unchanged as {name}: {exc.msg} (line {exc.lineno}).')
        key = name.casefold()
        if key in used:
            raise ValueError('Duplicate generated filename: ' + name)
        used.add(key)
        files.append((name, body.rstrip('\r\n') + '\n'))
    return files, warnings


def save_project(reply, query, root):
    files, warnings = extract_files(str(reply or ''), str(query or ''))
    if not files:
        return None
    # Reject file/directory collisions before creating any output.
    keys = {name.casefold() for name, _ in files}
    for name, _ in files:
        for parent in pathlib.PurePosixPath(name).parents:
            if parent.as_posix().casefold() in keys:
                raise ValueError('Generated file/directory collision: ' + name)
    root = pathlib.Path(root).resolve()
    base = root / 'generated_projects'
    slug = project_name(query)
    now = datetime.datetime.now().astimezone()
    version = now.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8]
    directory = base / slug / version
    # Resolve before writing to avoid escaping through an existing junction/symlink.
    if not directory.resolve().is_relative_to(root):
        raise ValueError('Generated project directory escapes V6.')
    directory.mkdir(parents=True, exist_ok=False)
    primary = next((name for name, _ in files if pathlib.PurePosixPath(name).suffix.lower() in SOURCE_EXTENSIONS and not name.startswith('tests/')), files[0][0])
    primary = next((name for name, _ in files if not name.lower().startswith('tests/') and pathlib.PurePosixPath(name).name in ('main.py', 'app.py', 'index.html')), primary)
    manifest = {'schema_version': 1, 'name': slug, 'created_at': now.isoformat(),
                'request': query, 'primary_file': primary, 'files': [], 'warnings': warnings,
                'verification': 'Not run by the project saver; consult V6 verification output.'}
    for name, content in files:
        destination = directory / pathlib.PurePosixPath(name)
        if not destination.resolve().is_relative_to(directory.resolve()):
            raise ValueError('Generated file escapes its project.')
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(content)
        manifest['files'].append({'path': name, 'sha256': hashlib.sha256(destination.read_bytes()).hexdigest()})
    readme = directory / ('_v6/README.md' if 'readme.md' in keys else 'README.md')
    readme.parent.mkdir(parents=True, exist_ok=True)
    lines = [f'# {slug}', '', 'Generated by V6. Each request has its own version folder.', '',
             '## Request', '', query, '', '## Files', '', *('- `' + name + '`' for name, _ in files),
             '', 'Primary source: `' + primary + '`.', '', '## Running and checking', '',
             'Open a terminal in this project folder. Review the source and dependencies before running it.',
             'V6 reports actual checks separately; saving a file does not mean its behavior was tested.']
    if primary.endswith('.py') and not primary.endswith('.draft.py'):
        lines.extend(['', 'For a standalone Python script: `python "' + primary + '"`.'])
    elif primary.endswith('.html'):
        lines.extend(['', 'Open `' + primary + '` in a browser.'])
    if warnings:
        lines.extend(['', '## Draft warnings', '', *warnings])
    readme.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    (directory / 'project.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return str(directory / pathlib.PurePosixPath(primary))
