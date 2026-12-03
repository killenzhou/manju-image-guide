"""Background transcription queue and cached per-clip results."""
import json
import os
import queue
import subprocess
import threading
from pathlib import Path

from wireless import APP

class Speech:
    def __init__(self, root, write):
        self.root=root
        self.write=write
        self.pending=set()
        self.lock=threading.RLock()
        self.work=queue.Queue()
        self.process=None
        self.responses=None
        threading.Thread(target=self.run,daemon=True).start()

    def cache(self,key,sid):
        return self.root/'.review-feedback'/key/f'transcript-{sid}.json'

    def status(self,key,sid):
        with self.lock:
            p=self.cache(key,sid)
            if (key,sid) in self.pending:
                return dict(status='pending')
            if p.is_file():
                try:
                    return json.loads(p.read_text(encoding='utf-8'))
                except (OSError,ValueError):
                    pass
            return dict(status='idle')

    def enqueue(self,key,sid,p,retry=False):
        with self.lock:
            state=self.status(key,sid)
            if state['status']=='idle' or (retry and state['status']=='error'):
                self.pending.add((key,sid))
                self.work.put((key,sid,p))
                return dict(status='pending')
            return state

    def spawn(self):
        exe=APP/'director_tool_env/Scripts/python.exe'
        if not exe.is_file():
            raise RuntimeError('找不到协同审阅平台的 FunASR 环境')
        log=self.root/'.review-feedback'/'transcription.log'
        log.parent.mkdir(parents=True,exist_ok=True)
        with log.open('ab') as err:
            proc=subprocess.Popen([str(exe),str(Path(__file__).with_name('funasr_worker.py')),str(APP)],
                                 stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,
                                 text=True,encoding='utf-8',bufsize=1,
                                 creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                                 env={**os.environ,'PYTHONUTF8':'1','OMP_NUM_THREADS':'4'})
        responses=queue.Queue()
        def collect():
            for line in proc.stdout:
                responses.put(line)
            responses.put(None)
        threading.Thread(target=collect,daemon=True).start()
        self.process=proc
        self.responses=responses

    def release(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process=None
        self.responses=None

    def run(self):
        while True:
            try:
                key,sid,p=self.work.get(timeout=120)
            except queue.Empty:
                # Don't occupy GPU memory indefinitely between review sessions.
                self.release()
                continue
            try:
                if not self.process or self.process.poll() is not None:
                    self.spawn()
                proc=self.process
                proc.stdin.write(json.dumps(dict(path=str(p)),ensure_ascii=False)+'\n')
                proc.stdin.flush()
                response=self.responses.get(timeout=180)
                if not response:
                    raise RuntimeError('FunASR 进程已退出，请重试')
                result=json.loads(response)
            except queue.Empty:
                if self.process:
                    self.process.kill()
                self.process=None
                result=dict(status='error',message='本地转写超时，可以重试')
            except Exception as e:
                result=dict(status='error',message=str(e))
            with self.lock:
                try:
                    self.write(self.cache(key,sid),result)
                except OSError:
                    pass
                finally:
                    self.pending.discard((key,sid))
