"""One isolated persistent worker, durable sequential queue, and observed GPU telemetry."""
from __future__ import annotations
import contextlib, json, os, queue, subprocess, threading, time
from pathlib import Path
from .core import CREATE_NO_WINDOW, ident, now, read_wave

class GPU:
    def __init__(self): self.last=None; self.total_wh=0.; self.observed_seconds=0.; self.lock=threading.Lock(); self.stop_event=threading.Event(); threading.Thread(target=self.loop,daemon=True).start()
    def loop(self):
        while not self.stop_event.is_set():
            try:
                p=subprocess.run(['nvidia-smi','--query-gpu=power.draw,utilization.gpu,memory.used,memory.total,temperature.gpu','--format=csv,noheader,nounits','-i','0'],capture_output=True,text=True,timeout=4,creationflags=CREATE_NO_WINDOW)
                a=[float(x.strip()) for x in p.stdout.strip().splitlines()[0].split(',')]; t=time.monotonic()
                if p.returncode or len(a)!=5: raise ValueError()
                with self.lock:
                    if self.last and 0<t-self.last['t']<6:
                        dt=t-self.last['t']; self.total_wh+=(self.last['watts']+a[0])/2*dt/3600; self.observed_seconds+=dt
                    self.last={'watts':a[0],'util':a[1],'vram':a[2],'vram_total':a[3],'temperature':a[4],'t':t}
            except Exception:
                with self.lock: self.last=None
            self.stop_event.wait(1)
    def snapshot(self):
        with self.lock: return {'gpu':dict(self.last) if self.last else None,'wh':self.total_wh,'observed_seconds':self.observed_seconds}
    def close(self): self.stop_event.set()

class Worker:
    def __init__(self,root,script=None): self.root=Path(root); self.script=Path(script or Path(__file__).with_name('worker.py')); self.process=None; self.path=None; self.messages=None; self.lock=threading.Lock(); self.log=None
    def start(self,python):
        if self.process and self.process.poll() is None and self.path==python: return
        self.stop()
        if not python or not Path(python).is_file(): raise ValueError('Select the Python executable from your Qwen environment in Setup.')
        self.root.mkdir(parents=True,exist_ok=True); self.log=open(self.root/'worker.log','a',encoding='utf-8'); self.messages=queue.Queue()
        env=os.environ|{'PYTHONUTF8':'1','PYTHONUNBUFFERED':'1','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1'}
        self.process=subprocess.Popen([python,'-u',str(self.script)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.log,encoding='utf-8',errors='replace',text=True,bufsize=1,creationflags=CREATE_NO_WINDOW,env=env)
        self.path=python; proc=self.process; messages=self.messages
        def receive():
            try:
                for line in proc.stdout:
                    try: messages.put(json.loads(line))
                    except (ValueError,TypeError): continue
            finally: messages.put({'dead':True})
        threading.Thread(target=receive,daemon=True).start()
    def call(self,python,payload,timeout=1800):
        with self.lock:
            self.start(python); rid=ident(); request={'id':rid,**payload}; self.process.stdin.write(json.dumps(request,ensure_ascii=False)+'\n'); self.process.stdin.flush(); end=time.monotonic()+timeout
            while time.monotonic()<end:
                try: msg=self.messages.get(timeout=min(1,max(.01,end-time.monotonic())))
                except queue.Empty: continue
                if msg.get('dead'): raise RuntimeError('Qwen process stopped unexpectedly. Open Setup diagnostics; the passage is not marked complete.')
                if msg.get('id')!=rid: continue
                if not msg.get('ok'): raise RuntimeError(msg.get('error','Model request failed.'))
                return msg['result']
            self.stop(); raise TimeoutError('Qwen did not respond before the render timeout. Retry the passage after checking the engine.')
    def stop(self):
        if self.process:
            p=self.process; self.process=None
            with contextlib.suppress(Exception): p.terminate(); p.wait(timeout=5)
            if p.poll() is None:
                with contextlib.suppress(Exception): p.kill(); p.wait(timeout=3)
            for f in (p.stdin,p.stdout):
                with contextlib.suppress(Exception): f.close()
        if self.log:
            with contextlib.suppress(Exception): self.log.close()
            self.log=None
        self.path=None

class Runner:
    def __init__(self,store,worker=None,gpu=None):
        self.store=store; self.worker=worker or Worker(store.root/'logs'); self.gpu=gpu or GPU(); self.stop_event=threading.Event(); self.wake=threading.Event(); self.enabled=False; self.current=None; self.started=None; self.reason='Ready to render'; self.session_seconds=0.; self.session_wh=0.; self.probe_result=None; self.probe_busy=False; self.probe_error=''; self.active_lock=threading.Lock(); self.last_activity=time.monotonic(); self.thread=threading.Thread(target=self.loop,daemon=True); self.thread.start()
    def start(self):
        if self.probe_busy: raise ValueError('Wait for the setup check to finish.')
        cfg=self.store.settings()
        if not cfg['python'] or not Path(cfg['python']).is_file(): raise ValueError('Complete the Qwen engine setup first.')
        self.enabled=True; self.reason='Rendering queued passages'; self.wake.set()
    def pause(self): self.enabled=False; self.reason='Paused after current passage' if self.current else 'Paused'
    def cancel(self): self.pause(); self.store.cancel_pending(); self.reason='Pending jobs cancelled; current passage may finish'
    def probe(self):
        if self.current or self.enabled or self.probe_busy: raise ValueError('Pause rendering and wait for the active passage before checking setup.')
        self.probe_busy=True; self.probe_result=None; self.probe_error=''; cfg=self.store.settings()
        def run():
            try: self.probe_result=self.worker.call(cfg['python'],{'op':'probe','model':cfg['model'],'device':cfg['device']},timeout=120)
            except Exception as e: self.probe_error=str(e)
            finally: self.probe_busy=False; self.last_activity=time.monotonic()
        threading.Thread(target=run,daemon=True).start()
    def state(self):
        cfg=self.store.settings(); g=self.gpu.snapshot(); seconds=self.session_seconds+(time.monotonic()-self.started if self.current and self.started else 0)
        return {'enabled':self.enabled,'current':self.current,'reason':self.reason,'probe_busy':self.probe_busy,'probe_result':self.probe_result,'probe_error':self.probe_error,'gpu':g['gpu'],'session_wh':round(self.session_wh,5),'session_seconds':round(seconds,2),'session_cost':seconds/3600*cfg['watts']/1000*cfg['rate'],'elapsed':round(time.monotonic()-self.started,1) if self.current and self.started else 0}
    def loop(self):
        while not self.stop_event.is_set():
            if not self.enabled:
                if not self.probe_busy and not self.current and time.monotonic()-self.last_activity>30 and self.worker.process:
                    with self.worker.lock: self.worker.stop()
                self.wake.wait(.4); self.wake.clear(); continue
            try: cfg=self.store.settings(); j=self.store.claim()
            except Exception as e: self.enabled=False; self.reason='Queue error: '+str(e); continue
            if j is None: self.enabled=False; self.reason='Queue finished'; self.last_activity=time.monotonic(); continue
            self.current={'id':j['id'],'project':j['project'],'segment':j['segment']}; self.started=time.monotonic(); before=self.gpu.snapshot(); p=json.loads(j['profile']); target=self.store.root/'tmp'/(j['id']+'.wav'); target.parent.mkdir(parents=True,exist_ok=True); target.unlink(missing_ok=True)
            try:
                self.worker.call(cfg['python'],{'op':'render','model':p['model'],'device':cfg['device'],'voice':p['voice'],'language':p['language'],'instruction':p['instruction'],'text':j['text'],'output':str(target)})
                sec=time.monotonic()-self.started; wh=max(0,self.gpu.snapshot()['wh']-before['wh']); self.store.finish(j,target,sec,wh)
                self.reason='Passage saved'
            except Exception as e:
                sec=time.monotonic()-self.started; wh=max(0,self.gpu.snapshot()['wh']-before['wh']); self.store.fail(j,e,sec,wh); self.enabled=False; self.reason='Stopped for review: '+str(e)[:230]
                with self.worker.lock: self.worker.stop()
            finally:
                target.unlink(missing_ok=True); self.session_seconds+=sec; self.session_wh+=wh; self.current=None; self.started=None; self.last_activity=time.monotonic()
            cost=self.session_seconds/3600*cfg['watts']/1000*cfg['rate']
            if cfg['budget']>0 and cost>=cfg['budget']: self.enabled=False; self.reason='Estimated session energy budget reached; paused between passages'
        with self.worker.lock: self.worker.stop()
    def close(self):
        self.stop_event.set(); self.enabled=False; self.wake.set(); self.gpu.close()
        # Normal shutdown during inference is refused by UI/server; emergency stop leaves recoverable running row.
        if not self.current and not self.probe_busy:
            self.thread.join(timeout=2)
            with self.worker.lock: self.worker.stop()
