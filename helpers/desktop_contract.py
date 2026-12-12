"""Per-turn desktop evidence tracking shared by CLI and API agent loops."""
import json
import re
from helpers.tool_executor import is_read_only_tool_call
from helpers.tool_outcomes import tool_result_is_error

DIRECTIVE='''Desktop/browser execution: inspect the real desktop or accessibility tree, act on an observed control, then inspect again. Never describe an unexecuted click as done. Video/song titles are page content, not application names. For YouTube playback use control_desktop action play_youtube_video with target set to the video/song title (optional position: bottom right). This action inspects, selects a matching visible title, and verifies playback. Use playback_status to inspect the real desktop player. Do not use a converter, downloader, bookmarks, or a separate headless browser for a request to play a video in the user's open browser. If a label such as Play is absent, inspect the video titles and open the requested video first. A click or navigation request alone does not prove playback. Report an actual obstacle when verification fails.'''


class DesktopContract:
    def __init__(self):
        self.active=False;self.playback=False;self.inspected=False;self.attempted=False
        self.acted=False;self.pending=False;self.verified=False;self.failed=False
        self.reinspect=None;self.alternative=None;self.recovery_attempts=0

    def install(self,query,messages):
        if re.fullmatch(r'(?:try |do (?:it )?)?again[.!?]*',query.strip(),re.I):
            query=next((m.get('content','') for m in reversed(messages) if m.get('role')=='user' and isinstance(m.get('content'),str) and m.get('content')!=query),query)
        self.active=bool(re.search(r'\b(open|launch|click|press|type|scroll|play|start|pause|resume|move|drag)\b',query,re.I) and
                         (re.search(r'\b(youtube|yt|video|vid|browser|window|app|screen|desktop|mouse|cursor|button)\b',query,re.I) or re.match(r'^(?:(?:please|can you|can u|could you|js|just)\s+)*(open|launch)\b',query,re.I)))
        if re.search(r'\b(?:how (?:do|can|would)|explain|write a story|don[\x27’]?t|do not)\b',query,re.I):self.active=False
        self.playback=self.active and bool(re.search(r'\b(youtube|yt|video|vid|music)\b',query,re.I))
        # Positional follow-ups such as "open aria math in the bottom right".
        if self.active and re.search(r'\b(?:bottom|top) (?:right|left)\b',query,re.I):
            self.playback=any(re.search(r'\b(youtube|yt)\b',str(m.get('content','')),re.I) for m in messages[-8:])

    def select(self,calls,registered):
        if not self.active or not calls:return calls,''
        if self.reinspect:
            call=self.reinspect;self.reinspect=None
            from helpers.task_runtime import emit
            emit('recovery','Inspecting the desktop after a failed action')
            return [call],'The failed action was not repeated. Inspect this fresh observation before choosing the next action.'
        if self.alternative:
            call=self.alternative;self.alternative=None;self.recovery_attempts+=1
            from helpers.task_runtime import emit
            emit('recovery','Trying the observed accessibility control')
            return [call],'Using the newly observed control through accessibility instead of repeating the failed click.'
        name,args=calls[0]
        if name not in ('control_desktop','control_browser'):return calls,''
        if (name=='control_desktop' and not self.inspected and
                not is_read_only_tool_call(name,args,registered) and args.get('action') not in ('play_youtube_video','click_video','browser_click_video')):
            return [('control_desktop',{'action':'inspect_ui_elements',**({'window':args['window']} if args.get('window') else {})})], 'Inspect this actual desktop observation, then regenerate the focused action.'
        return calls[:1], 'Later UI actions were discarded. Observe the first result before the next action.' if len(calls)>1 else ''

    def observe(self,name,args,result,registered):
        if not self.active or name not in ('control_desktop','control_browser','control_player'):return
        try:data=result if isinstance(result,dict) else json.loads(result)
        except (ValueError,TypeError):data={}
        if not isinstance(data,dict):data={}
        readonly=is_read_only_tool_call(name,args,registered)
        if readonly:
            if not tool_result_is_error(result):
                self.inspected=True
                failed=getattr(self,'last_failed',None)
                if failed and self.recovery_attempts<=1 and failed.get('action') in ('see_and_click','find_and_click') and ("'"+str(failed.get('target',''))+"'") in str(result):
                    self.alternative=('control_desktop',dict(failed,action='click_ui_element',exact=True))
                if self.acted:self.pending=False
                if data.get('verified') is True:
                    self.verified=True;self.attempted=True;self.acted=True;self.pending=False
            return
        self.attempted=True;self.failed=tool_result_is_error(result)
        if self.failed and self.recovery_attempts<1 and name=='control_desktop' and not any(t in str(result).lower() for t in ('timeout','timed out','busy','unknown outcome','execution_may_continue','aborted by user')):
            self.last_failed=args;self.reinspect=('control_desktop',{'action':'inspect_ui_elements',**({'window':args['window']} if args.get('window') else {})});self.recovery_attempts+=1
        if not self.failed:
            self.acted=True;self.pending=data.get('verified') is not True
            self.verified=data.get('verified') is True

    def feedback(self,reply):
        if not self.active:return ''
        # Actual failed attempts can end with an honest obstacle, never a success claim.
        honest=bool(reply and re.search(r"\b(couldn[\x27’]?t|cannot|can[\x27’]?t|unable|failed|not (?:verified|playing|opened)|unverified)\b",reply,re.I))
        claim=bool(reply and re.search(r"\b(i[\x27’]?ve|i have|successfully|playback started|should be (?:playing|starting|running)|music is playing|video is playing)\b",reply,re.I))
        if self.failed and honest and not claim:
            if self.reinspect or self.alternative:return 'Inspect fresh desktop evidence and try the observed alternative method before handing the action back to the user.'
            return ''
        if not self.attempted or not self.acted:return 'Execute the requested desktop action with tools before finishing. Inspect the actual page and select the requested video title; do not hand the click back to the user without an actual failed attempt.'
        if self.pending:return 'The desktop action is unverified. Inspect the actual window after the action before claiming completion.'
        if self.playback and not self.verified:return 'Playback is unverified. Use play_youtube_video or playback_status to observe a matching watch page and a playing player; do not claim music started from a click alone.'
        return ''
