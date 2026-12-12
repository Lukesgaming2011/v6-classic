"""Observed YouTube navigation and playback; never guess thumbnail coordinates."""
import json
import re
import time
from urllib.parse import urlencode, urlparse


def words(text):return re.findall(r'[\w]+',str(text).casefold())


def player_state(elements, target=''):
    names=[str(e.get('Name','')) for e in elements]
    documents=[e for e in elements if e.get('ControlType')=='Document']
    urls=[str(e.get('Value','')) for e in elements]
    watch=any(urlparse('https://'+u if not u.startswith(('http://','https://')) else u).hostname in ('www.youtube.com','youtube.com','m.youtube.com','youtu.be') and
              ('/watch' in u or 'youtu.be/' in u) for u in urls)
    tokens=set(words(target))
    title=next((str(e.get('Name','')) for e in documents if not tokens or tokens.issubset(set(words(e.get('Name',''))))), '')
    pause=next((n for n in names if re.fullmatch(r'Pause(?:\s*\(k\))?',n,re.I)),None)
    play=next((n for n in names if re.fullmatch(r'Play(?:\s*\(k\))?',n,re.I)),None)
    advertisement=any(re.match(r'^(?:Skip ads?|Visit advertiser)(?:\b|$)',n,re.I) for n in names)
    return dict(verified=bool(watch and title and pause and not advertisement),watch_page=watch,title=title,advertisement=advertisement,
                playing=bool(pause),play_control=play)


def video_target(elements, query, position=''):
    tokens=set(words(query));candidates=[];seen=set()
    for element in elements:
        name=str(element.get('Name',''));key=' '.join(words(name))
        if element.get('ControlType') not in ('Hyperlink','ListItem') or not key or key in seen:continue
        if not tokens.issubset(set(words(name))):continue
        try:box=[float(n) for n in str(element.get('BoundingBox','')).split(',')]
        except ValueError:continue
        if len(box)!=4 or box[2]<=0 or box[3]<=0 or element.get('IsOffscreen'):continue
        if element.get('IsEnabled') is False:continue
        seen.add(key);candidates.append((name,box))
    if not candidates:return None
    position=position.replace('_',' ')
    if position in ('bottom right','bottom left','top right','top left'):
        candidates.sort(key=lambda item:((-1 if position.startswith('bottom') else 1)*item[1][1],
                                         (-1 if position.endswith('right') else 1)*item[1][0]))
    else:candidates.sort(key=lambda item:(len(set(words(item[0]))-tokens),item[1][1],item[1][0]))
    return candidates[0][0]


class DesktopDriver:
    def __init__(self):self.window='YouTube'
    def inspect(self):
        from helpers import ui_automation
        return ui_automation.inspect_window_elements(self.window,max_depth=20,max_elements=600,timeout=4)
    def focus(self):
        from tools.control_desktop import _activate_window
        title=_activate_window('YouTube')
        if title:self.window=title
        return bool(title)
    def navigate(self,url):
        import webbrowser
        return webbrowser.open(url)
    def click(self,name):
        from helpers import ui_automation
        return ui_automation.click_element_by_name(name,self.window,exact=True)[0]
    def wait(self):time.sleep(.5)


def perform(action, target='', position='', driver=None):
    driver=driver or DesktopDriver();target=str(target or '').strip()
    def result(status,**details):return json.dumps(dict(status=status,action=action,**details),ensure_ascii=False)
    # Fresh observations are mandatory, including when the caller requests a retry.
    observed=driver.inspect()
    if action=='playback_status':
        state=player_state(observed,target)
        return result('success',**state,elements=observed[:80])
    if action=='open_url':
        url=target if target.startswith(('http://','https://')) else 'https://'+target
        parsed=urlparse(url)
        if parsed.scheme not in ('http','https') or not parsed.hostname:return result('error',error='Provide an HTTP or HTTPS URL',verified=False)
        if not driver.navigate(url):return result('error',error='The browser did not accept navigation',verified=False)
        return result('success',verified=False,navigation_requested=url,
                      note='Navigation was requested. Inspect the browser before claiming the destination loaded.')
    query=target or 'music'
    state=player_state(observed,query)
    if state['verified']:return result('success',**state)
    candidate=video_target(observed,query,position)
    if not candidate and not (state['watch_page'] and state['title']):
        url='https://www.youtube.com/results?'+urlencode({'search_query':query})
        if not driver.navigate(url):return result('error',error='Could not open YouTube search',verified=False)
        for _ in range(3):
            driver.wait();observed=driver.inspect();candidate=video_target(observed,query,position)
            if candidate:break
    if not driver.focus():return result('error',error='Could not focus the YouTube window',verified=False)
    # Re-read after focus: foreground changes can alter the target's bounds/state.
    observed=driver.inspect();state=player_state(observed,query)
    if state['verified']:return result('success',**state)
    candidate=video_target(observed,query,position)
    if candidate:
        if not driver.click(candidate):return result('error',error='The observed video could not be clicked',target=candidate,verified=False)
    elif state['watch_page'] and state['title'] and state['play_control']:
        if not driver.click(state['play_control']):return result('error',error='The observed Play control could not be clicked',verified=False)
    else:return result('error',error='No visible matching YouTube video or player control was found. Inspect the page and use its exact title; no guessed click was made.',verified=False)
    for _ in range(3):
        driver.wait();observed=driver.inspect();state=player_state(observed,query)
        if state['verified']:return result('success',**state,selected=candidate)
        if state['watch_page'] and state['title'] and state['play_control']:
            if not driver.click(state['play_control']):break
    return result('error',error='The click was sent, but a matching watch page and playing player were not observed.',verified=False,elements=observed[:80])
