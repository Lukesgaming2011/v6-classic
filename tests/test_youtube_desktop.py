import json
import unittest
from unittest.mock import patch
from types import SimpleNamespace,MethodType
import io
from helpers.youtube_desktop import perform,player_state,video_target
from helpers.fast_commands import parse_command,try_execute
from helpers.action_observation import ActionObservationGuard


def link(title,x=100,y=100):return dict(Name=title,ControlType='Hyperlink',BoundingBox=f'{x},{y},300,100',IsEnabled=True,IsOffscreen=False)
def player(title='Aria Math',paused=False,url='https://www.youtube.com/watch?v=fixture'):
    return [dict(Name=title+' - YouTube',ControlType='Document'),dict(Name='Address and search bar',ControlType='Edit',Value=url),dict(Name='Play (k)' if paused else 'Pause (k)',ControlType='Button')]


class Driver:
    def __init__(self,states,click_ok=True):self.states=iter(states);self.current=[];self.clicks=[];self.urls=[];self.events=[];self.click_ok=click_ok
    def inspect(self):
        self.events.append('read');self.current=next(self.states,self.current);return self.current
    def navigate(self,url):self.events.append('navigate');self.urls.append(url);return True
    def focus(self):self.events.append('focus');return True
    def click(self,name):self.events.append('click');self.clicks.append(name);return self.click_ok
    def wait(self):pass


class YouTubeTests(unittest.TestCase):
    def test_matching_title_clicked_and_playback_observed(self):
        page=[link('Aria Math')];driver=Driver([page,page,player()])
        result=json.loads(perform('play_youtube_video','Aria Math',driver=driver))
        self.assertTrue(result['verified']);self.assertEqual(driver.clicks,['Aria Math'])
        self.assertEqual(driver.events,['read','focus','read','click','read'])

    def test_no_random_grid_or_badge_click_when_target_missing(self):
        driver=Driver([[link('Other video'),link('9:31'),link('2 million views')]])
        result=json.loads(perform('play_youtube_video','Aria Math',driver=driver))
        self.assertFalse(result['verified']);self.assertEqual(driver.clicks,[])
        self.assertEqual(driver.urls,['https://www.youtube.com/results?search_query=Aria+Math'])

    def test_requested_bottom_right_selected(self):
        page=[link('Aria Math original',100,100),link('Aria Math live',900,700)]
        self.assertEqual(video_target(page,'Aria Math','bottom right'),'Aria Math live')

    def test_watch_page_must_match_title_and_player_state(self):
        self.assertTrue(player_state(player(),'Aria Math')['verified'])
        self.assertFalse(player_state(player(paused=True),'Aria Math')['verified'])
        self.assertFalse(player_state(player('Other song'),'Aria Math')['verified'])
        self.assertFalse(player_state(player(url='https://example.test/watch?v=fixture'),'Aria Math')['verified'])
        self.assertFalse(player_state(player()+[dict(Name='Skip ads')],'Aria Math')['verified'])

    def test_paused_player_uses_observed_play_control(self):
        driver=Driver([player(paused=True),player(paused=True),player()])
        self.assertTrue(json.loads(perform('play_youtube_video','Aria Math',driver=driver))['verified'])
        self.assertEqual(driver.clicks,['Play (k)'])

    def test_failed_click_never_claims_success(self):
        page=[link('Aria Math')];driver=Driver([page,page],False)
        self.assertFalse(json.loads(perform('play_youtube_video','Aria Math',driver=driver))['verified'])

    def test_successful_click_without_playback_is_unverified(self):
        page=[link('Aria Math')];driver=Driver([page,page,[]])
        result=json.loads(perform('play_youtube_video','Aria Math',driver=driver))
        self.assertEqual(result['status'],'error');self.assertFalse(result['verified'])

    def test_status_never_clicks_and_already_playing_is_idempotent(self):
        for action in ('playback_status','play_youtube_video'):
            driver=Driver([player()]);self.assertTrue(json.loads(perform(action,'Aria Math',driver=driver))['verified'])
            self.assertEqual(driver.clicks,[]);self.assertEqual(driver.urls,[])

    def test_open_url_does_not_stop_at_focusing_existing_browser(self):
        driver=Driver([[]]);data=json.loads(perform('open_url','https://youtube.com/watch?v=new',driver=driver))
        self.assertEqual(driver.urls,['https://youtube.com/watch?v=new']);self.assertFalse(data['verified'])

    def test_offscreen_targets_are_not_clicked(self):
        item=link('Aria Math');item['IsOffscreen']=True
        self.assertIsNone(video_target([item],'Aria Math'))

    def test_latest_chat_phrases_route_to_video_not_application(self):
        history=[dict(role='user',content='play music i have yt opened')]
        for text in ('js open aria math in the bottom right','play Aria Math on youtube','mb can u js open youtube then and play sum music on there?','play music i have yt opened'):
            with self.subTest(text=text):
                command=parse_command(text,history);self.assertIsNotNone(command)
                self.assertEqual(command[1]['action'],'play_youtube_video')
        self.assertIsNone(parse_command('Explain how to play Aria Math on youtube'))

    def test_fast_reply_reports_verified_evidence_only(self):
        response=try_execute('play Aria Math on youtube',[],lambda *a:json.dumps({'status':'error','verified':False,'error':'Player not found'}),{'control_desktop':{}})
        self.assertIn("couldn't verify",response['reply']);self.assertNotIn('playback started',response['reply'])


class DesktopCompletionTests(unittest.TestCase):
    def guard(self,query='play music i have yt opened'):
        guard=ActionObservationGuard({'control_desktop':{},'control_browser':{}})
        guard.install([dict(role='user',content=query)]);return guard

    def test_unexecuted_chat_claims_are_withheld(self):
        for reply in ("I've opened the Aria Math application and positioned it in the bottom right.","I've clicked the play button for you! The music should be starting now.","I've opened YouTube and restarted the conversion process."):
            self.assertIn('Execute',self.guard().completion_feedback(reply))

    def test_click_alone_cannot_prove_playback(self):
        guard=self.guard();guard.observe([('control_desktop',{'action':'see_and_click','target':'Aria Math'})],['Clicked'],None)
        self.assertIn('unverified',guard.completion_feedback('Music is playing'))

    def test_read_before_dependent_click_and_one_action_per_step(self):
        guard=self.guard();calls=guard.select([('control_desktop',{'action':'see_and_click','target':'Aria Math'}),('control_desktop',{'action':'press_key','target':'k'})])
        self.assertEqual(calls,[('control_desktop',{'action':'inspect_ui_elements'})])

    def test_verified_composite_can_complete(self):
        guard=self.guard();guard.observe([('control_desktop',{'action':'play_youtube_video','target':'Aria Math'})],[json.dumps({'status':'success','verified':True})],None)
        self.assertEqual(guard.completion_feedback('YouTube reports Aria Math playing.'),'')

    def test_actual_failure_can_report_obstacle_but_not_invent_success(self):
        guard=self.guard();guard.observe([('control_desktop',{'action':'play_youtube_video','target':'Aria Math'})],[json.dumps({'status':'error','verified':False,'error':'No video'})],None)
        self.assertIn('Inspect fresh',guard.completion_feedback("I couldn't verify playback because no matching video was visible."))
        recovery=guard.select([('control_desktop',{'action':'play_youtube_video','target':'Aria Math'})])
        self.assertEqual(recovery[0][1]['action'],'inspect_ui_elements')
        guard.observe(recovery,['Error: No matching visible controls'],None)
        self.assertEqual(guard.completion_feedback("I couldn't verify playback because no matching video was visible."),'')
        self.assertIn('Execute',guard.completion_feedback("I've clicked Play for you."))


class DesktopApiTests(unittest.TestCase):
    def run_turn(self,replies,streaming,runner):
        from test_agentic_reliability import api_namespace
        env=api_namespace(iter(replies),runner)
        env['registered_tools']={'control_desktop':{'arguments':'action: play_youtube_video|playback_status\ntarget: video title'}}
        messages=[dict(role='user',content='Please click the Aria Math video on the YouTube page and verify that it plays.')]
        if not streaming:return env['run_agentic_turn'](messages,max_steps=6)
        handler=SimpleNamespace(wfile=io.BytesIO())
        for name in ('_extract_last_user_query','_prepare_agentic_messages','_execute_agentic_step_tools'):
            setattr(handler,name,MethodType(env[name],handler))
        env['_stream_agentic_turn'](handler,messages,0,300,'fixture',0,max_steps=6)
        return ''.join(json.loads(line[6:])['choices'][0].get('delta',{}).get('content','') for line in handler.wfile.getvalue().decode().splitlines() if line.startswith('data: {'))

    def test_invented_claims_never_reach_client_in_both_modes(self):
        for streaming in (False,True):
            calls=[]
            result=self.run_turn(["I've opened the Aria Math application.","I've clicked Play for you.","The music should be starting now."],streaming,lambda *args:calls.append(args))
            self.assertIn("couldn't verify",result);self.assertNotIn("I've clicked",result);self.assertEqual(calls,[])

    def test_verified_native_tool_can_finish_in_both_modes(self):
        for streaming in (False,True):
            calls=[]
            def runner(*args):calls.append(args);return json.dumps(dict(status='success',verified=True,title='Aria Math'))
            result=self.run_turn(['<<TOOL:control_desktop>>\n{"action":"play_youtube_video","target":"Aria Math"}\n<<END_TOOL>>','YouTube reports Aria Math playing.'],streaming,runner)
            self.assertIn('Aria Math playing',result);self.assertEqual(len(calls),1)


class NativeAccessibilityTests(unittest.TestCase):
    def test_window_scope_and_literal_names_are_preserved(self):
        from helpers import ui_automation
        with patch.object(ui_automation.subprocess,'run',return_value=SimpleNamespace(stdout='INVOKED::Aria Math::ControlType.Hyperlink::')) as run:
            ok,_=ui_automation.click_element_by_name("Aria's $(literal)","YouTube [test]",exact=True)
            self.assertTrue(ok);script=run.call_args.args[0][-1]
            self.assertIn("$targetName = 'Aria''s $(literal)'",script)
            self.assertIn("if ($targetTitle -ne '') { Write-Output 'NOT_FOUND'; exit }",script)
            self.assertIn('if (-not $targetEl -and $false)',script)

    def test_accessibility_values_are_returned_without_live_ui(self):
        from helpers import ui_automation
        with patch.object(ui_automation.subprocess,'run',return_value=SimpleNamespace(stdout=json.dumps(player()))) as run:
            elements=ui_automation.inspect_window_elements('YouTube',max_depth=20,max_elements=600,timeout=4)
            self.assertTrue(player_state(elements,'Aria Math')['verified'])
            self.assertIn('Value = $value',run.call_args.args[0][-1]);self.assertEqual(run.call_args.kwargs['timeout'],4)
