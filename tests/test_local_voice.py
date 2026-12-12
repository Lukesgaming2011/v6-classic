import tempfile
from pathlib import Path
import unittest
from unittest.mock import MagicMock,patch
import numpy as np
from helpers import voice_helpers as voice


class VoiceTests(unittest.TestCase):
    def test_internal_actions_are_not_spoken(self):
        text='Hello. <<TOOL:write_file>>\n{"secret":"not speech"}\n<<END_TOOL>> <think>private</think> Ready.'
        self.assertEqual(voice.clean_text_for_tts(text),'Hello. Ready.')
        self.assertEqual(voice.clean_text_for_tts('<|tool_call>call:run{arg:1}<tool_call|>Done.'),'Done.')

    def test_silence_does_not_invoke_recognizer(self):
        with patch.object(voice,'get_whisper_model') as get:
            self.assertEqual(voice.transcribe_audio(np.zeros(16000,dtype='float32')),'')
            get.assert_not_called()

    def test_stereo_resampled_and_transcribed_locally(self):
        model=MagicMock();model.transcribe.return_value={'text':' hello '}
        with patch.object(voice,'get_whisper_model',return_value=model):
            self.assertEqual(voice.transcribe_audio(np.ones((24000,2),dtype='float32')*.1,24000),'hello')
        audio=model.transcribe.call_args.args[0]
        self.assertEqual(audio.shape,(16000,))
        self.assertEqual(audio.dtype,np.float32)
        self.assertFalse(model.transcribe.call_args.kwargs['fp16'])
        self.assertFalse(model.transcribe.call_args.kwargs['condition_on_previous_text'])

    def test_recognizer_cached_on_cpu_and_loads_explicit_local_path(self):
        import whisper
        with tempfile.TemporaryDirectory() as folder:
            local=Path(folder)/'small.pt';local.write_bytes(b'fixture')
            with patch.object(voice,'whisper_model',None),patch.object(voice,'WHISPER_MODEL','small'), \
                 patch.object(voice,'VOICE_SETTINGS',{'whisper_cache':folder}),patch.object(whisper,'load_model') as load:
                first=voice.get_whisper_model();second=voice.get_whisper_model()
                self.assertIs(first,second)
                load.assert_called_once_with(str(local),device='cpu')

    def test_missing_weights_never_trigger_model_download(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(voice,'whisper_model',None),patch.object(voice,'WHISPER_MODEL','missing'), \
                 patch.object(voice,'VOICE_SETTINGS',{'whisper_cache':folder}):
                with self.assertRaisesRegex(RuntimeError,'Local Whisper weights missing'): voice.get_whisper_model()

    def test_playback_replacement_does_not_revive_cancelled_worker(self):
        with patch.object(voice.threading,'Thread'),patch('winsound.PlaySound'), \
             patch.object(voice,'tts_playback_thread',None):
            voice.play_tts('first');first=voice.tts_stop_event
            voice.play_tts('second');second=voice.tts_stop_event
            self.assertTrue(first.is_set());self.assertFalse(second.is_set())
            voice.stop_tts();self.assertTrue(second.is_set())

    def test_microphone_failure_returns_control_to_chat(self):
        with patch.object(voice,'_record_mic_input',side_effect=RuntimeError('device missing')):
            self.assertEqual(voice.record_mic_input(),'')
            self.assertIn('device missing',voice.last_voice_error)

    def test_mic_silence_does_not_send_audio_to_whisper(self):
        import sounddevice
        def stream(**kwargs):
            result=MagicMock()
            result.__enter__.side_effect=lambda: kwargs['callback'](np.zeros((100,1),dtype='float32'),100,None,None)
            return result
        with patch.object(sounddevice,'InputStream',side_effect=stream), \
             patch('msvcrt.kbhit',return_value=False),patch.object(voice.time,'sleep'), \
             patch.object(voice.time,'time',side_effect=range(100)), \
             patch.object(voice,'transcribe_audio') as transcribe:
            self.assertEqual(voice._record_mic_input(),'')
            transcribe.assert_not_called()

    def test_continuous_sound_stops_at_recording_limit(self):
        import sounddevice
        def stream(**kwargs):
            result=MagicMock()
            result.__enter__.side_effect=lambda: kwargs['callback'](np.ones((100,1),dtype='float32'),100,None,None)
            return result
        with patch.object(sounddevice,'InputStream',side_effect=stream), \
             patch('msvcrt.kbhit',return_value=False),patch.object(voice.time,'sleep'), \
             patch.object(voice.time,'time',side_effect=range(100)), \
             patch.object(voice,'VOICE_SETTINGS',{'max_record_seconds':1}), \
             patch.object(voice,'transcribe_audio',return_value='hello') as transcribe:
            self.assertEqual(voice._record_mic_input(),'hello')
            transcribe.assert_called_once()

    def test_mic_command_injects_transcript_as_user_input(self):
        from helpers.cli_commands import handle_slash_command
        helper=MagicMock();helper.record_mic_input.return_value='What time is it?'
        context={'voice_helpers':helper}
        self.assertEqual(handle_slash_command('/mic',context),(True,False))
        self.assertEqual(context['injected_user_input'],'What time is it?')

    def test_voice_commands_toggle_modes_without_opening_microphone(self):
        from helpers.cli_commands import handle_slash_command
        helper=MagicMock();context={'voice_helpers':helper,'TTS_ENABLED':False,'continuous_voice_mode':False}
        handle_slash_command('/tts',context);self.assertTrue(context['TTS_ENABLED'])
        handle_slash_command('/listen',context);self.assertTrue(context['continuous_voice_mode'])
        helper.record_mic_input.assert_not_called()


if __name__=='__main__': unittest.main()
