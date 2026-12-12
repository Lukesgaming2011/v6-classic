// The submitted source runs in a separate QuickJS WebAssembly VM, never Node eval.
import {getQuickJS} from 'quickjs-emscripten';
let input='';for await(const part of process.stdin)input+=part;
const {code}=JSON.parse(input),module=await getQuickJS(),runtime=module.newRuntime();
runtime.setMemoryLimit(512*1024*1024); // Contain a VM allocation failure inside this worker.
const vm=runtime.newContext(),logs=[];let logBytes=0;
const consoleObject=vm.newObject();
const log=vm.newFunction('log',(...args)=>{
  const line=args.map(arg=>{try{return JSON.stringify(vm.dump(arg));}catch{return '[unserializable]';}}).join(' ');
  if(logBytes+line.length<=1024*1024){logs.push(line);logBytes+=line.length;}
});
vm.setProp(consoleObject,'log',log);vm.setProp(vm.global,'console',consoleObject);log.dispose();consoleObject.dispose();
let output;
try{
  const result=vm.evalCode(String(code),'learning.js');
  if(result.error){output={status:'error',error:vm.dump(result.error),logs};result.error.dispose();}
  else{
    let value=vm.dump(result.value);result.value.dispose();
    if(typeof value==='bigint')value=String(value);
    const pending=runtime.executePendingJobs();
    if(pending.error){output={status:'error',error:vm.dump(pending.error),logs};pending.error.dispose();}
    else output={status:'success',result:value??null,logs};
  }
  let encoded=JSON.stringify(output);
  if(encoded.length>4*1024*1024)encoded=JSON.stringify({status:'error',error:'Sandbox result exceeds the transport size; save a smaller result.',logs:[]});
  process.stdout.write(encoded);
}catch(error){process.stdout.write(JSON.stringify({status:'error',error:String(error),logs}));}
finally{vm.dispose();runtime.dispose();}
