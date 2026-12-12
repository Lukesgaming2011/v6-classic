"""Access the local NAS through the active V6 workspace."""
import json
from urllib.error import HTTPError, URLError

name = 'nas_library'
description = 'Check NAS dashboard resources, container health, top processes, media requests and download activity; inventory movie files or directories; manage explicitly requested additions to Sonarr and Radarr.'
arguments = ('action: status, list_movies, list_directories, list_library, service_status, lookup, or add.\n'
             'service: sonarr or radarr for list_library, service_status, or lookup.\n'
             'title: movie or TV series to look up. Add uses only the current user request.\n'
             'sort: path, name, or year for lists. offset: start of page, use next_offset to continue.')


def execute(args):
    from helpers.task_runtime import CURRENT
    from tools.media_menu import workspace

    task=CURRENT.get()
    if task is None:
        return 'Error: NAS tools need an active V6 workspace chat.'
    try:
        return workspace('/api/internal/nas/'+task.id,
                         {'action':args.get('action','status'),'service':args.get('service'),'title':args.get('title',''),
                          'sort':args.get('sort','path'),'offset':args.get('offset',0)})
    except HTTPError as exc:
        try:
            detail=json.loads(exc.read()).get('detail')
        except (ValueError,OSError):
            detail=None
        return f'Error: NAS request failed ({exc.code}). {detail or ""}'
    except (URLError,OSError,ValueError):
        return 'Error: The local NAS integration could not be reached.'
