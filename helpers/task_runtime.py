"""Request-scoped progress and cooperative cancellation for the local API."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import re
import threading
import time
from helpers.tool_outcomes import tool_result_is_error

CURRENT=ContextVar('v6_task',default=None)
TASKS={};LOCK=threading.RLock()


class TaskCancelled(RuntimeError):pass


class Task:
    def __init__(self,key):
        self.id=key;self.cancelled=threading.Event();self.lock=threading.RLock();self.events=[]
        self.workers=0;self.executing=0;self.sequence=0;self.done=False;self.state='running';self.updated=time.time()
        self.stop_unconfirmed=False
        self.add('started','Task started')
    def add(self,kind,label,**extra):
        with self.lock:
            self.sequence+=1;self.updated=time.time();self.events.append(dict(sequence=self.sequence,time=self.updated,kind=kind,label=label,**extra))
            if len(self.events)>500:self.events=self.events[-500:]
    def finish(self,failed=False):
        with self.lock:
            previous=self.state;was_done=self.done
            self.done=True
            if self.cancelled.is_set():
                self.state = ('stopping' if self.workers or self.executing
                              else 'failed' if self.stop_unconfirmed else 'stopped')
            else:
                self.state = 'failed' if failed else 'completed'
            if not was_done or previous!=self.state:
                label = {'stopping':'Waiting for the current action to finish','stopped':'Task stopped',
                         'failed':'Task ended with an error','completed':'Reply finished'}[self.state]
                self.add(self.state, 'Could not confirm that the job stopped'
                         if self.state == 'failed' and self.stop_unconfirmed else label)
    def cancel(self):
        with self.lock:
            if self.done and not (self.workers or self.executing):return self.snapshot()
            if self.cancelled.is_set():return self.snapshot()
            self.cancelled.set();self.state='stopping';self.add('stopping','Stop requested; no further actions will start')
            if self.done:self.finish()
            return self.snapshot()
    def snapshot(self):
        with self.lock:return dict(id=self.id,state=self.state,active_actions=max(self.executing,self.workers),events=list(self.events),updated=self.updated)


def checkpoint():
    task=CURRENT.get()
    if task and task.cancelled.is_set():raise TaskCancelled('Task stopped before the next action')


def emit(kind,label,**extra):
    task=CURRENT.get()
    if task:
        task.add(kind,label,**extra)
        root=os.environ.get('V6_AGENT_DATA_ROOT')
        if kind=='verified_file' and extra.get('sha256') and root and re.fullmatch(r'[a-f0-9]{32}',task.id):
            try:
                folder=Path(root)/'task-receipts'
                folder.mkdir(exist_ok=True)
                target=folder/(task.id+'.json')
                pending=target.with_suffix('.tmp')
                with task.lock:
                    receipts=[event for event in task.events if event['kind']=='verified_file'][-20:]
                    pending.write_text(json.dumps(receipts),encoding='utf-8')
                    pending.replace(target)
            except OSError:
                task.add('recovery','Could not save file recovery evidence')


def tracked(name,args,run):
    checkpoint();task=CURRENT.get()
    if task:
        with task.lock:task.executing+=1
        task.add('tool_started','Using '+name,tool=name,action=str(args.get('action',''))[:80])
    try:
        result=run()
        if task:
            error=tool_result_is_error(result);verified=None
            try:
                data=result if isinstance(result,dict) else json.loads(result)
                if isinstance(data,dict):verified=data.get('verified')
            except (ValueError,TypeError):pass
            task.add('tool_failed' if error else 'tool_finished',name+(' failed' if error else ' finished'),tool=name,verified=verified is True)
        return result
    finally:
        if task:
            with task.lock:task.executing-=1
            if task.done and task.cancelled.is_set():task.finish()


def worker_started(task):
    if task:
        with task.lock:task.workers+=1
def worker_finished(task):
    if task:
        with task.lock:task.workers-=1
        if task.done and task.cancelled.is_set():task.finish()


def follow_background_job(label, state, cancel, active_states):
    """Keep a task stoppable until its newly submitted job reaches a terminal state."""
    task = CURRENT.get()
    if not task:
        return
    worker_started(task)

    def monitor():
        sent_cancel = False
        failures = 0
        try:
            while True:
                try:
                    status = state()
                    if status not in active_states:
                        task.add('background_finished', f'{label}: {status.replace("_", " ")}')
                        break
                    if task.cancelled.is_set() and not sent_cancel:
                        cancel()
                        sent_cancel = True
                    failures = 0
                except Exception:
                    failures += 1
                    if failures >= 3:
                        with task.lock:
                            task.stop_unconfirmed = True
                            task.add('recovery', f'{label}: could not confirm job status')
                        break
                time.sleep(0.25)
        finally:
            worker_finished(task)

    try:
        threading.Thread(target=monitor, daemon=True, name='V6BackgroundJob').start()
    except RuntimeError:
        worker_finished(task)
        task.add('recovery', f'{label}: use the job controls to check status or stop')


@contextmanager
def request_scope(handler):
    key=handler.headers.get('X-V6-Task-ID','')
    if not re.fullmatch(r'[a-f0-9]{32}',key):yield;return
    with LOCK:
        for old in list(TASKS):
            previous = TASKS[old]
            with previous.lock:
                if previous.done and not (previous.workers or previous.executing) and time.time()-previous.updated > 3600:
                    del TASKS[old]
        if key in TASKS:raise ValueError('Task identifier already used')
        task=TASKS[key]=Task(key)
    token=CURRENT.set(task);failed=False
    try:yield
    except Exception:failed=True;raise
    finally:task.finish(failed);CURRENT.reset(token)


def handle(handler,method):
    match=re.fullmatch(r'/v1/tasks/([a-f0-9]{32})(/cancel)?',handler.path.split('?')[0])
    if not match:return False
    if not handler._authenticated():return True
    with LOCK:task=TASKS.get(match[1])
    code=200 if task else 404
    if method=='POST' and match[2] and task:data=task.cancel()
    elif method=='GET' and not match[2] and task:data=task.snapshot()
    else:code=404;data={'error':'Task not found'}
    raw=json.dumps(data).encode();handler.send_response(code);handler.send_header('Content-Type','application/json');handler.send_header('Content-Length',str(len(raw)));handler.end_headers();handler.wfile.write(raw)
    return True
