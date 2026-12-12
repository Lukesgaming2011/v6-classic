import asyncio
from pathlib import Path
import tempfile
import unittest

from helpers.learning_sandbox import LearningSandbox


class SandboxTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.sandbox=LearningSandbox(Path(self.temp.name)/'workspace')

    async def test_real_code_with_functions_loops_and_console(self):
        result=await self.sandbox.execute('run_code',{'code':'function fact(n){let v=1;for(let i=2;i<=n;i++)v*=i;return v;} console.log("checked"); ({answer:fact(6),verified:fact(0)===1});'})
        self.assertEqual(result['status'],'success',result)
        self.assertEqual(result['result'],{'answer':720,'verified':True});self.assertIn('checked',result['logs'][0])

    async def test_host_objects_and_network_are_absent(self):
        result=await self.sandbox.execute('run_code',{'code':'[typeof process,typeof require,typeof fetch,typeof WebSocket,typeof Deno,typeof Bun] '})
        self.assertEqual(result['result'],['undefined']*6)
        blocked=await self.sandbox.execute('run_code',{'code':'process.mainModule.require("fs").readFileSync("C:/Windows/win.ini")'})
        self.assertEqual(blocked['status'],'error')
        constructor=await self.sandbox.execute('run_code',{'code':'({}).constructor.constructor("return process")()'})
        self.assertEqual(constructor['status'],'error')

    async def test_code_and_result_can_be_resumed_from_saved_workspace_paths(self):
        result=await self.sandbox.execute('run_code',{'code':'21*2'})
        self.assertTrue((self.sandbox.root/result['code_path']).is_file())
        self.assertTrue((self.sandbox.root/result['result_path']).is_file())
        resumed=await self.sandbox.execute('run_code',{'path':result['code_path']})
        self.assertEqual(resumed['result'],42)

    async def test_workspace_files_and_path_escape_rejected(self):
        result=await self.sandbox.execute('write_file',{'path':'experiments/a.js','text':'1+2'})
        self.assertEqual(result['status'],'success')
        self.assertEqual((await self.sandbox.execute('read_file',{'path':'experiments/a.js'}))['text'],'1+2')
        self.assertIn('experiments'+__import__('os').sep+'a.js',(await self.sandbox.execute('list_files',{}))['files'])
        for path in ('../outside.txt','C:/Windows/test.txt','/outside','NUL','nested/COM1.txt','x.txt:stream'):
            self.assertEqual((await self.sandbox.execute('write_file',{'path':path,'text':'bad'}))['status'],'error',path)
        self.assertFalse((Path(self.temp.name)/'outside.txt').exists())

    async def test_stop_terminates_infinite_code(self):
        task=asyncio.create_task(self.sandbox.execute('run_code',{'code':'while(true) {}'}))
        for _ in range(50):
            if self.sandbox.process:break
            await asyncio.sleep(.02)
        self.assertIsNotNone(self.sandbox.process);process=self.sandbox.process
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):await asyncio.wait_for(task,5)
        self.assertIsNotNone(process.returncode);self.assertIsNone(self.sandbox.process)

    async def test_tools_do_not_expose_shell(self):
        self.assertEqual((await self.sandbox.execute('run_command',{'command':'whoami'}))['status'],'error')
        self.assertEqual((await self.sandbox.execute('calculate',{'expression':'17*19'}))['result'],'323')


if __name__=='__main__':unittest.main()
