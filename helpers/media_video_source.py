"""Conservative, passive matching of a Windows media title to a YouTube watch URL."""
import re
from urllib.parse import urlparse,parse_qs


def youtube_id(value):
    value=str(value or '').strip()
    if not value.startswith(('https://','http://')):value='https://'+value
    parsed=urlparse(value)
    if parsed.username or parsed.password:return None
    host=(parsed.hostname or '').lower()
    if host=='youtu.be':key=parsed.path.strip('/')
    elif host in ('youtube.com','www.youtube.com','m.youtube.com','music.youtube.com'):
        if parsed.path=='/watch':key=parse_qs(parsed.query).get('v',[''])[0]
        elif parsed.path.startswith(('/shorts/','/live/')):key=parsed.path.split('/')[2]
        else:return None
    else:return None
    return key if re.fullmatch(r'[\w-]{11}',key,flags=re.ASCII) else None


def title_key(value):
    value=re.sub(r'^\(\d+\)\s*','',str(value or ''))
    value=re.sub(r'\s+-\s+(?:Google Chrome|Microsoft Edge|Mozilla Firefox)\s*$','',value,flags=re.I)
    value=re.sub(r'\s+-\s+YouTube(?:\s+-.*)?$','',value,flags=re.I)
    return ' '.join(value.casefold().split())


def recognize(session,elements,*,include_music=True):
    def match_url(value):
        url=str(value or '').strip()
        parsed=urlparse(url if '://' in url else 'https://'+url)
        if not include_music and parsed.hostname=='music.youtube.com':return None
        return youtube_id(url)
    documents=[e for e in elements if e.get('ControlType')=='Document' and not e.get('IsOffscreen')
               and title_key(e.get('Name'))==title_key(session.get('title'))]
    # A browser may omit its document until the page's accessibility tree loads.
    # A matching YouTube window title can corroborate its visible address bar.
    matching_window=any(
        element.get('ControlType')=='Window'
        and re.search(r'\s+-\s+YouTube\b',str(element.get('Name','')),re.I)
        and title_key(element.get('Name'))==title_key(session.get('title'))
        for element in elements
    )
    if not documents and not matching_window:return None
    ids={key for e in documents if (key:=match_url(e.get('Value')))}
    if not ids:
        # Some Chromium versions expose the URL only on the address bar.
        ids={key for e in elements if e.get('ControlType')=='Edit'
             and not e.get('IsOffscreen')
             and ('address' in str(e.get('Name','')).lower() or e.get('AutomationId')=='addressEditBox')
             and (key:=match_url(e.get('Value')))}
    if len(ids)!=1:return None
    key=ids.pop()
    return {'video_id':key,'url':'https://www.youtube.com/watch?v='+key,'title':session['title']}


def resolve(session):
    if session.get('source') not in ('Chrome','Edge','Firefox'):return None
    from helpers.ui_automation import inspect_window_elements
    # Reading a matching window never activates it or changes tabs/playback.
    elements=inspect_window_elements(session['title'],max_depth=16,max_elements=450,timeout=6,url_browser=session['source'])
    return recognize(session,elements)
