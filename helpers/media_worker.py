"""Private subprocess entry point. All native SMTC operations run here."""
import asyncio,json,pathlib,sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from helpers import supersonic_controller as controller
async def main():
 for line in sys.stdin:
  try:
   request=json.loads(line);action=request['action']
   if action=='now_playing':
    from helpers.now_playing import snapshot
    result=await snapshot()
   elif action=='session_control':
    from helpers.now_playing import control
    value=request.get('value') or {};result=await control(value.get('action'),value)
   else:result=await controller._async_get_status() if action=='status' else await controller._async_control(action,request.get('value'))
   print(json.dumps({'ok':True,'result':result},ensure_ascii=True),flush=True)
  except Exception as exc:print(json.dumps({'ok':False,'result':str(exc)}),flush=True)
if __name__=='__main__':asyncio.run(main())
