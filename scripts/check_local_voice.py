"""Check local TTS/STT without loading Gemma or uploading microphone audio.

Default: render a voice sample, transcribe that WAV, and check device settings.
--play plays the sample; --mic additionally records one bounded microphone turn.
"""
import argparse
from datetime import datetime,timezone
import json
from pathlib import Path
import re
import socket
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from helpers import voice_helpers as voice

TEXT='Hello. My voice runs locally. You can speak to me through your microphone.'


def word_error_rate(expected,actual):
    left=re.findall(r"[a-z0-9']+",expected.lower());right=re.findall(r"[a-z0-9']+",actual.lower())
    row=list(range(len(right)+1))
    for index,word in enumerate(left,1):
        current=[index]
        for j,other in enumerate(right,1):
            current.append(min(current[-1]+1,row[j]+1,row[j-1]+(word!=other)))
        row=current
    return row[-1]/max(1,len(left))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--play',action='store_true')
    parser.add_argument('--mic',action='store_true')
    parser.add_argument('--output',type=Path,default=ROOT/'logs/local-voice'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
    voice.configure(cfg.get('voice',{}))
    report=dict(status='running',network='blocked during model loading and inference',device='cpu',
                input_test='device settings only; no microphone recording unless --mic',expected=TEXT)
    try:
        # Both are blocked, including libraries that create sockets directly.
        with patch('socket.create_connection',side_effect=RuntimeError('Voice check is offline')), \
             patch.object(socket.socket,'connect',side_effect=RuntimeError('Voice check is offline')):
            report['audio']=voice.synthesize_to_file(TEXT,out/'voice-sample.wav')
            report['transcript']=voice.transcribe_audio(out/'voice-sample.wav')
            report['word_error_rate']=word_error_rate(TEXT,report['transcript'])
            import sounddevice as sd
            input_device=voice.VOICE_SETTINGS.get('input_device')
            sd.check_input_settings(device=input_device,channels=1,dtype='float32',samplerate=16000)
            report['microphone']=dict(sd.query_devices(input_device,kind='input'))
            report['output']=dict(sd.query_devices(kind='output'))
            if args.play:
                import winsound
                winsound.PlaySound(str(out/'voice-sample.wav'),winsound.SND_FILENAME)
            if args.mic:
                report['microphone_transcript']=voice.record_mic_input()
            report['status']='passed' if report['transcript'] and report['word_error_rate']<=.25 else 'failed'
    except Exception as exc:
        report.update(status='failed',error=f'{type(exc).__name__}: {exc}')
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,indent=2))
    return 0 if report['status']=='passed' else 1


if __name__=='__main__': raise SystemExit(main())
