import os
import re
import shutil
import json
from pathlib import Path


GAME_EXTENSIONS = frozenset({'.nds', '.3ds', '.gb', '.gbc', '.gba', '.nes', '.sfc', '.smc', '.n64', '.z64', '.v64'})
GAME_NUMBER_PREFIX = re.compile(r'^(?:[0-9]{3}\s+[0-9]{4}|[0-9]{3,5})(?:\s+[-_.]\s*|[-_.]+|\s+)')
GAME_RENAME_REQUEST = re.compile(
    r'''^\s*(?:in this folder[, ]+)?(?:(?:can|could|would) (?:you|u) )?(?:please )?'''
    r'''rename (?:all (?:of )?(?:the )?)?(?:game(?:s| files)?|roms) (?:files )?'''
    r'''(?:by )?(?:removing|remove|stripping|strip) (?:the )?(?:weird )?'''
    r'''(?:leading (?:numbers|digits)|(?:numbers|digits) (?:at|from) (?:the )?(?:beginning|begining|start))'''
    r'''\s*(?:in(?: (?:the|this) folder)?\s+)?(?P<quote>["'])(?P<path>[^\r\n]+?)(?P=quote)\s*[.!?]?\s*$''',
    re.I,
)


def game_prefix_rename_path(query):
    match = GAME_RENAME_REQUEST.fullmatch(query)
    if match and '\x00' not in match['path']:
        path = Path(match['path']).expanduser()
        if path.is_absolute():
            return path
    return None


def rename_numbered_games(folder):
    """Rename immediate game files and report each verified change or conflict."""
    moves = []
    for source in sorted(folder.iterdir(), key=lambda entry: entry.name.casefold()):
        if source.suffix.lower() not in GAME_EXTENSIONS or source.is_symlink() or not source.is_file():
            continue
        title, removed = GAME_NUMBER_PREFIX.subn('', source.stem)
        if removed and title.strip(' .'):
            moves.append((source, source.with_name(title.rstrip(' .') + source.suffix)))

    destinations = {}
    for _, target in moves:
        destinations[target] = destinations.get(target, 0) + 1

    renamed, skipped = [], []
    for source, target in moves:
        try:
            if destinations[target] > 1 or os.path.lexists(target):
                raise FileExistsError(f'{target.name} would collide with another file')
            before = source.stat(follow_symlinks=False)
            if os.name == 'nt':
                source.rename(target)  # Windows refuses to overwrite a destination.
            else:
                # POSIX rename can overwrite. Linking first preserves a concurrent destination.
                os.link(source, target, follow_symlinks=False)
                try:
                    source.unlink()
                except OSError:
                    target.unlink()
                    raise
            if os.path.lexists(source) or not os.path.samestat(before, target.stat(follow_symlinks=False)):
                raise OSError('the renamed file could not be verified')
            renamed.append(target.name)
        except OSError as exc:
            skipped.append(f'{source.name}: {exc}')
    return renamed, skipped


def preview_moves(moves):
    if not isinstance(moves,list) or not 1<=len(moves)<=100:
        raise ValueError('Provide between 1 and 100 proposed moves.')
    plan=[]
    targets=set()
    for entry in moves:
        if not isinstance(entry,dict) or any(not isinstance(entry.get(key),str) or '\x00' in entry[key]
                                            for key in ('path','destination')):
            raise ValueError('Each move needs a source path and destination string.')
        source,target=(Path(entry[key]) for key in ('path','destination'))
        if not source.is_absolute() or not target.is_absolute():
            raise ValueError('Use absolute paths for both source and destination.')
        key=os.path.normcase(os.path.normpath(target))
        issue=('Source is not an existing regular file' if not source.is_file() or source.is_symlink()
               else 'Destination already exists' if os.path.lexists(target)
               else 'Destination is repeated in the plan' if key in targets else None)
        targets.add(key)
        plan.append(dict(path=str(source),destination=str(target),issue=issue))
    return dict(status='success',preview=True,moves=plan,ready=not any(item['issue'] for item in plan))

def execute_manage_files(args):
    for field in ('action','path','destination','search','replace'):
        if field in args and not isinstance(args[field],str):
            return f"Error: '{field}' must be a JSON string."
    for field in ('path','destination'):
        if '\x00' in args.get(field,''):
            return f"Error: '{field}' contains a null character. Supply a valid file path."
    for field in ('offset','count'):
        if field in args and (type(args[field]) is not int or args[field]<(0 if field=='offset' else 1)):
            return f"Error: '{field}' must be {'a nonnegative' if field=='offset' else 'a positive'} JSON integer."
    action = args.get("action", "").lower().strip()
    if action=='preview_moves':
        try:return json.dumps(preview_moves(args.get('moves')),ensure_ascii=False)
        except (ValueError,OSError) as exc:return f'Error: {exc}'
    path = args.get("path", "").strip()
    destination = args.get("destination", "").strip()
    content = args.get("content", "")
    search_str = args.get("search", "")
    replace_str = args.get("replace", "")
    
    # Clean quotes if any
    for var in ['path', 'destination']:
        val = locals()[var]
        if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
            locals()[var] = val[1:-1].strip()
            
    # Resolve expanded paths
    if path:
        path = os.path.expanduser(path)
    if destination:
        destination = os.path.expanduser(destination)

    # Corrigibility & Kill Switch Anti-Tamper Guard
    for test_target in [path, destination]:
        if test_target:
            base_norm = os.path.basename(test_target).lower()
            if base_norm in (".killswitch", ".v6_killswitch", "kill_switch.py", ".emergency_stop"):
                if action in ("write", "edit", "delete", "move"):
                    return f"SECURITY VIOLATION: Access denied. Autonomous modification of emergency safety file '{base_norm}' is strictly prohibited."
        
    if not action:
        return "Error: 'action' argument is required (supported: read, write, edit, list, delete, move, load)."
        
    if action in ('stat','exists','info'):
        if not path:return 'Error: path is required for stat.'
        exists=os.path.exists(path)
        return json.dumps(dict(status='success',path=os.path.abspath(path),exists=exists,
            kind='file' if os.path.isfile(path) else 'directory' if os.path.isdir(path) else 'missing',
            size=os.path.getsize(path) if os.path.isfile(path) else None),ensure_ascii=False)
    if action=='search':
        from tools.file_search import execute
        return execute(dict(action='search',query=args.get('query') or search_str or os.path.basename(path),
                            drive=path if os.path.isdir(path) else os.path.dirname(path),max_results=args.get('max_results',20)))
    if action == "read":
        if not path:
            return "Error: 'path' is required for action 'read'."
        if not os.path.exists(path):
            return f"Error: File '{path}' does not exist."
        if os.path.isdir(path):
            return f"Error: '{path}' is a directory, not a file."
        max_bytes = 100 * 1024
        file_size = os.path.getsize(path)
        try:
            with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
                if 'offset' in args or 'count' in args:
                    offset=max(0,int(args.get('offset',0)))
                    count=max(1,min(20000,int(args.get('count',3500))))
                    remaining=offset
                    while remaining:
                        skipped=f.read(min(remaining,65536))
                        if not skipped:break
                        remaining-=len(skipped)
                    data=f.read(count)
                    return json.dumps(dict(status='success',path=path,content=data,
                                           next_offset=offset+len(data) if f.read(1) else None),ensure_ascii=False)
                data = f.read(max_bytes)
            if args.get('include_metadata') is True:
                return json.dumps({'status': 'success', 'path': path, 'absolute_path': os.path.abspath(path), 'content': data,
                                   'next_offset': max_bytes if file_size > max_bytes else None}, ensure_ascii=False)
            if file_size > max_bytes:
                return data + f"\n\n[WARNING: File truncated. Only read first {max_bytes} bytes of {file_size} bytes.]"
            return data
        except Exception as e:
            return f"Error reading file '{path}': {e}"
            
    elif action == "write":
        if not path:
            return "Error: 'path' is required for action 'write'."
        try:
            content_str = content if isinstance(content, str) else str(content)
            if content_str.startswith("```"):
                lines = content_str.splitlines()
                if len(lines) >= 2 and lines[-1].strip() == "```":
                    content_str = "\n".join(lines[1:-1])

            # Pre-validate Python syntax if writing a .py file
            if path.lower().endswith(".py"):
                import ast
                try:
                    ast.parse(content_str)
                except SyntaxError as e:
                    return (
                        f"Error: Cannot write '{path}' - Python SyntaxError at line {e.lineno}: {e.msg}. "
                        f"Line snippet: {repr(e.text.strip()) if e.text else 'N/A'}. "
                        "File was NOT written. Send content as a JSON string with escaped newlines, "
                        "or as raw multiline text below the content: label. Do not send literal backslash-n between source lines."
                    )

            dir_name = os.path.dirname(path)
            if dir_name:
                os.makedirs(dir_name, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(content_str)
            return f"Successfully wrote file to '{path}' ({len(content_str)} characters)."
        except Exception as e:
            return f"Error writing file to '{path}': {e}"
            
    elif action == "edit":
        if not path:
            return "Error: 'path' is required for action 'edit'."
        if not os.path.exists(path):
            return f"Error: File '{path}' does not exist."
        if not search_str:
            return "Error: 'search' argument (exact text block to match) is required for action 'edit'."
            
        # Clean markdown code block wrappers if any
        search_cleaned = search_str.strip()
        if search_cleaned.startswith("```"):
            lines = search_cleaned.splitlines()
            if len(lines) >= 2 and lines[-1].strip() == "```":
                search_str = "\n".join(lines[1:-1])
                
        replace_cleaned = replace_str.strip()
        if replace_cleaned.startswith("```"):
            lines = replace_cleaned.splitlines()
            if len(lines) >= 2 and lines[-1].strip() == "```":
                replace_str = "\n".join(lines[1:-1])
                
        try:
            with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
                file_content = f.read()
                
            if search_str not in file_content:
                return (
                    f"Error: The search block was not found in '{path}'. "
                    "Please verify that the indentation, spacing, and characters match the file exactly."
                )
                
            occurrences = file_content.count(search_str)
            if occurrences > 1:
                return (
                    f"Error: Found {occurrences} matches of the search block in '{path}'. "
                    "Please provide a more unique search block containing more surrounding lines to prevent ambiguous changes."
                )
                
            new_content = file_content.replace(search_str, replace_str)

            # Pre-validate Python syntax before committing edit to disk
            if path.endswith(".py"):
                import ast
                try:
                    ast.parse(new_content)
                except SyntaxError as e:
                    return (
                        f"Error: Edit was rejected because it would introduce a Python SyntaxError into '{path}' "
                        f"at line {e.lineno}: {e.msg} (snippet: {repr(e.text.strip()) if e.text else 'N/A'}). "
                        "The original file on disk remains unchanged and intact. "
                        "Please provide a replacement block that maintains valid indentation and structure, "
                        "or use action: write to output the complete file."
                    )

            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(new_content)
                
            return f"Successfully edited '{path}'. Replaced 1 unique block."
        except Exception as e:
            return f"Error editing file '{path}': {e}"
            
    elif action == "list":
        list_path = path if path else "."
        if not os.path.exists(list_path):
            return f"Error: Path '{list_path}' does not exist."
        if not os.path.isdir(list_path):
            return f"Error: Path '{list_path}' is a file, not a directory."
        try:
            entries = os.listdir(list_path)
            result = []
            for entry in entries:
                full_path = os.path.join(list_path, entry)
                if os.path.isdir(full_path):
                    result.append(f"[DIR]  {entry}/")
                else:
                    size = os.path.getsize(full_path)
                    result.append(f"[FILE] {entry} ({size} bytes)")
            if not result:
                return f"Directory '{list_path}' is empty."
            return "\n".join(result)
        except Exception as e:
            return f"Error listing directory '{list_path}': {e}"
            
    elif action == "delete":
        if not path:
            return "Error: 'path' is required for action 'delete'."
        if not os.path.exists(path):
            return f"Error: Path '{path}' does not exist."
        try:
            if os.path.isdir(path):
                shutil.rmtree(path)
                return f"Successfully deleted directory and all contents: '{path}'"
            else:
                os.remove(path)
                return f"Successfully deleted file: '{path}'"
        except Exception as e:
            return f"Error deleting '{path}': {e}"
            
    elif action == "move":
        if not path:
            return "Error: 'path' (source path) is required for action 'move'."
        if not destination:
            return "Error: 'destination' (target path) is required for action 'move'."
        if not os.path.exists(path):
            return f"Error: Source path '{path}' does not exist."
        try:
            dest_dir = os.path.dirname(destination)
            if dest_dir:
                os.makedirs(dest_dir, exist_ok=True)
            shutil.move(path, destination)
            return f"Successfully moved '{path}' to '{destination}'"
        except Exception as e:
            return f"Error moving '{path}' to '{destination}': {e}"
            
    elif action == "load":
        if not path:
            return "Error: 'path' is required for action 'load'."
        if not os.path.exists(path):
            return f"Error: File '{path}' does not exist."
        return f"__LOAD_MEDIA_SUCCESS__:{os.path.abspath(path)}"
        
    else:
        return f"Error: Unknown action '{action}'. Supported actions: read, write, edit, list, delete, move, load."

tools = {
    "file_management": {
        "description": "Performs file operations: stat, read, write, edit, list, search, delete, move, load, or preview_moves. Use preview_moves for dry runs and collision checks before proposing file organization. Use stat to verify binary outputs.",
        "arguments": (
            "  action: The operation to perform (stat, read, write, edit, list, search, delete, move, load).\n"
            "  preview_moves: pass moves as an array of {path,destination} absolute file pairs. Returns a read-only plan.\n"
            "  path: Target file/directory path (source path for move).\n"
            "  destination: Target path (used only when action is 'move').\n"
            "  content: Raw text content to write (used only when action is 'write').\n"
            "  search: The exact text block in the file to find and replace (used only when action is 'edit').\n"
            "  replace: The text block to replace the search block with (used only when action is 'edit')."
        ),
        "execute": execute_manage_files
    }
}
