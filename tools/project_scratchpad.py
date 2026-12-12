"""Store project notes in the chat associated with the current V6 task."""
import json
from urllib.error import HTTPError, URLError

name = 'project_scratchpad'
description = 'Read, replace, or clear local project notes in the current saved chat. Use for decisions, verified progress, file paths, and next steps.'
arguments = 'action: read, write, or clear.\ncontent: replacement notes, up to 4000 characters, for write.'


def execute(args):
    from helpers.task_runtime import CURRENT
    from tools.media_menu import workspace

    task = CURRENT.get()
    if task is None:
        return 'Error: The project scratchpad needs an active V6 workspace chat.'
    try:
        return workspace('/api/internal/scratchpad/' + task.id,
                         {'action': args.get('action', 'read'), 'content': args.get('content', '')})
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get('detail')
        except (ValueError, OSError):
            detail = None
        return f'Error: Scratchpad request failed ({exc.code}). {detail or ""}'
    except (URLError, OSError, ValueError):
        return 'Error: The local project scratchpad could not be reached.'
