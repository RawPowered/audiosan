"""Authenticated, loopback-only desktop web service. No CDN, telemetry upload, or public port."""
from __future__ import annotations
import contextlib, html, http.cookies, json, mimetypes, os, re, secrets, shutil, subprocess, sys, threading, time, traceback, urllib.parse, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from .core import Store, data_dir, discover_python, text_chapters, segment_text, validate_profile, read_wave, master_book, export_selection, atomic_bytes, ident, MAX_TEXT, MODEL, VOICES, CREATE_NO_WINDOW
from .runtime import Runner
from . import __version__
WEB=Path(__file__).with_name('web')

class App:
    def __init__(self,root,runner=None):
        self.store=Store(root); self.runner=runner or Runner(self.store); self.export={'running':False}; self.preview={'running':False,'id':None}; self.lock=threading.RLock(); self.server=None
    def state(self,pid=None):
        return {'version':__version__,'application_dir':str(Path(__file__).resolve().parent.parent),'settings':self.store.settings(),'projects':self.store.list_projects(),'runner':self.runner.state(),'jobs':self.store.jobs(pid),'metrics':self.store.metrics(pid),'export':dict(self.export),'preview':dict(self.preview),'root':str(self.store.root),'python_candidates':discover_python(),'voices':list(VOICES),'model':MODEL,'ffmpeg_found':shutil.which('ffmpeg') or '', 'ffprobe_found':shutil.which('ffprobe') or ''}
    def preview_render(self,d):
        if self.runner.current or self.runner.enabled or self.runner.probe_busy or self.preview['running']: raise ValueError('Pause rendering and wait for the active operation to finish.')
        p=validate_profile(d); text=d.get('text',''); cfg=self.store.settings(); mid=d.get('model',cfg['model']);
        if not isinstance(text,str) or not 1<=len(text.strip())<=900: raise ValueError('Preview text must be 1–900 characters.')
        if not cfg['python']: raise ValueError('Select your Qwen Python environment in Setup.')
        if not isinstance(mid,str) or len(mid)>2000: raise ValueError('Invalid model path.')
        self.preview={'running':True,'id':None,'error':''}; id=ident(); output=self.store.root/'previews'/(id+'.wav'); output.parent.mkdir(exist_ok=True)
        self.runner.probe_busy=True
        def run():
            try:
                self.runner.worker.call(cfg['python'],{'op':'render','text':text,'model':mid,'device':cfg['device'],'output':str(output),**p}); info=read_wave(output,180); self.preview={'running':False,'id':id,'info':info,'error':''}
            except Exception as e:
                output.unlink(missing_ok=True); self.preview={'running':False,'id':None,'error':str(e)}
            finally: self.runner.probe_busy=False; self.runner.last_activity=time.monotonic()
        threading.Thread(target=run,daemon=True).start()
    def export_book(self,d):
        if self.export['running']: raise ValueError('An export is already running.')
        if self.runner.current or self.runner.enabled or self.runner.probe_busy or self.preview['running'] or any(j['status']=='running' for j in self.store.jobs()): raise ValueError('Pause AI generation and let the current passage finish before exporting saved recordings.')
        source=d.get('source','human'); scope=d.get('scope','book'); selected=d.get('selected'); approved=bool(d.get('approved_only')); partial=bool(d.get('allow_partial'))
        # Reject an incomplete/invalid selection synchronously before starting work.
        selection=export_selection(self.store.project(d['project']),source,scope,selected,approved,partial)
        self.export={'running':True,'id':None,'error':'','format':d.get('format')}
        def work():
            try:
                eid,report=master_book(self.store,d['project'],d['format'],approved,source,scope,selected,partial,selection); self.export={'running':False,'id':eid,'report':report,'error':''}
            except Exception as e: self.export={'running':False,'id':None,'error':str(e)}
        threading.Thread(target=work,daemon=True).start()
    def browse(self,d):
        kind=d.get('kind');
        if kind not in ('python','ffmpeg','ffprobe','model'): raise ValueError('Invalid picker.')
        code='''import tkinter as t\nfrom tkinter import filedialog\nimport sys\nr=t.Tk();r.withdraw();r.attributes('-topmost',True)\ntry:\n p=filedialog.askdirectory(title='Choose Qwen checkpoint folder') if sys.argv[1]=='model' else filedialog.askopenfilename(title='Select '+sys.argv[1]+' executable',filetypes=[('Executable files','*.exe'),('All files','*')])\n print(p)\nfinally:r.destroy()'''
        p=subprocess.run([sys.executable,'-c',code,kind],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=180,creationflags=CREATE_NO_WINDOW,env=os.environ|{'PYTHONUTF8':'1'})
        if p.returncode: raise RuntimeError('Native file picker unavailable. Paste the path directly in Setup.')
        return {'path':p.stdout.strip()}
    def action(self,d):
        if not isinstance(d,dict): raise ValueError('Invalid request.')
        a=d.get('action'); pid=d.get('project'); sid=d.get('segment'); store=self.store; runner=self.runner
        with self.lock:
            if a=='settings':
                changes=d['changes'];
                if not isinstance(changes,dict): raise ValueError('Invalid settings.')
                if (runner.enabled or runner.current or runner.probe_busy or self.export['running']) and set(changes)&{'python','model','device','ffmpeg','ffprobe'}: raise ValueError('Wait for processing to finish before changing the runtime.')
                if set(changes)&{'python','model','device'}: runner.probe_result=None; runner.probe_error=''
                return store.save_settings(changes)
            if a=='probe': runner.probe(); return {'ok':True}
            if a=='browse': return self.browse(d)
            if a=='inspect':
                text=d.get('text',''); mode=d.get('mode','chapters'); result=text_chapters(text) if mode=='chapters' else {'chapters':[{'title':'Manuscript','text':text.strip()}],'excluded':[]}
                if len(text)>MAX_TEXT or not text.strip(): raise ValueError('Import a non-empty manuscript under 2 million characters.')
                return {'chapters':[{'title':c['title'],'words':len(c['text'].split()),'segments':len(segment_text(c['text']))} for c in result['chapters']],'excluded':[{'title':x['title'],'words':len(x['text'].split()),'preview':x['text'][:400]} for x in result['excluded']]}
            if a=='create': return {'id':store.create_project(d['title'],d['text'],d.get('mode','chapters'),bool(d.get('include_excluded')))}
            if a=='edit':
                if store.get_segment(sid)['approved']: raise ValueError('Unlock the approved take before editing.')
                store.edit_segment(sid,d['text']); return {'ok':True}
            if a=='profile': store.profile(pid,d['profile'],d['model']); return {'ok':True}
            if a=='enqueue':
                if self.preview['running'] or self.export['running'] or runner.probe_busy: raise ValueError('Wait for the other operation to finish.')
                cfg=store.settings()
                if not cfg['python'] or not Path(cfg['python']).is_file(): raise ValueError('Open Setup and select your working Qwen Python first.')
                jobs=store.enqueue(pid,d.get('scope','book'),d.get('selected'),bool(d.get('force')));
                if jobs: runner.start()
                return {'queued':len(jobs)}
            if a=='resume':
                if self.export['running'] or self.preview['running']: raise ValueError('Wait for processing to finish.')
                runner.start(); return {'ok':True}
            if a=='pause': runner.pause(); return {'ok':True}
            if a=='cancel': runner.cancel(); return {'ok':True}
            if a=='retry':
                if self.export['running'] or self.preview['running'] or runner.probe_busy: raise ValueError('Wait for processing to finish.')
                if not Path(store.settings()['python']).is_file(): raise ValueError('Configure Qwen in Setup first.')
                count=len(store.retry(pid));
                if count: runner.start()
                return {'queued':count}
            if a=='approve': store.approve(sid,d['value']); return {'ok':True}
            if a=='select_take': store.select_take(sid,d['take']); return {'ok':True}
            if a=='preview': self.preview_render(d); return {'ok':True}
            if a=='export': self.export_book(d); return {'ok':True}
            if a=='open_folder':
                path=store.root if not pid else store.root/'projects'/store.project(pid)['id']
                if os.name=='nt': os.startfile(str(path))
                else: subprocess.Popen(['xdg-open',str(path)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                return {'ok':True}
            if a=='shutdown':
                if runner.current or runner.probe_busy or self.export['running'] or self.preview['running']: raise ValueError('Pause the queue and let the current operation finish before exiting.')
                runner.pause(); threading.Thread(target=self.server.shutdown,daemon=True).start(); return {'ok':True}
            raise ValueError('Unknown action.')

class Handler(BaseHTTPRequestHandler):
    server_version='Audiosan/0.1'; protocol_version='HTTP/1.0'
    def log_message(self,*args): pass
    @property
    def app(self): return self.server.app
    def common(self):
        self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('X-Frame-Options','DENY'); self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
    def response(self,status,data,typ='application/json; charset=utf-8',headers=None):
        if isinstance(data,str): data=data.encode('utf-8')
        self.send_response(status); self.common(); self.send_header('Content-Type',typ); self.send_header('Content-Length',str(len(data)))
        for k,v in (headers or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(data)
    def js(self,obj,status=200): self.response(status,json.dumps(obj,ensure_ascii=False,allow_nan=False))
    def host_ok(self): return self.headers.get('Host')==self.server.host
    def auth(self):
        try:
            c=http.cookies.SimpleCookie(self.headers.get('Cookie','')); return self.host_ok() and 'audiosan' in c and secrets.compare_digest(c['audiosan'].value,self.server.token)
        except Exception: return False
    def do_GET(self):
        try:
            u=urllib.parse.urlsplit(self.path); q=urllib.parse.parse_qs(u.query)
            if not self.host_ok(): self.response(403,'Invalid local host','text/plain'); return
            if u.path=='/launch' and secrets.compare_digest(q.get('token',[''])[0],self.server.token):
                self.response(303,b'','text/plain',{'Location':'/','Set-Cookie':f'audiosan={self.server.token}; HttpOnly; SameSite=Strict; Path=/'}); return
            if not self.auth(): self.response(403,'Open Audiosan from its Windows launcher.','text/plain'); return
            if u.path in ('/','/styles.css','/app.js','/favicon.svg','/voiceover.js','/voiceover.css','/capture-worklet.js'):
                f=WEB/('index.html' if u.path=='/' else u.path[1:]); self.response(200,f.read_bytes(),mimetypes.guess_type(f)[0] or 'text/plain'); return
            if u.path=='/api/state': self.js(self.app.state(q.get('project',[None])[0])); return
            if u.path=='/api/project': self.js(self.app.store.project(q.get('id',[''])[0])); return
            if u.path=='/api/takes': self.js(self.app.store.takes(q.get('segment',[''])[0])); return
            if u.path=='/api/waveform': self.js(read_wave(self.app.store.file_for('takes',q.get('id',[''])[0]),240)); return
            if u.path=='/api/health': self.js({'ok':True}); return
            if u.path.startswith('/media/'):
                parts=u.path.split('/'); kind,id=parts[2:4] if len(parts)==4 else ('','')
                if kind=='previews':
                    if not re.fullmatch('[a-f0-9]{32}',id): raise ValueError('Invalid preview.')
                    f=self.app.store.root/'previews'/(id+'.wav')
                    if not f.is_file(): raise ValueError('Preview not found.')
                else: f=self.app.store.file_for(kind,id)
                self.stream(f,download=kind=='exports' and q.get('download')==['1']); return
            self.js({'error':'Not found'},404)
        except (ValueError,KeyError,FileNotFoundError) as e: self.js({'error':str(e)},400)
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception as e: self.js({'error':str(e)[:1000]},500)
    def stream(self,f,download=False):
        size=f.stat().st_size; start=0; end=size-1; status=200; r=self.headers.get('Range')
        if r:
            m=re.fullmatch(r'bytes=(\d*)-(\d*)',r)
            if not m: self.response(416,b'','text/plain',{'Content-Range':f'bytes */{size}'}); return
            a,b=m.groups()
            if a: start=int(a); end=min(end,int(b)) if b else end
            elif b and int(b)>0: start=max(0,size-int(b))
            else: start=size
            if start>end or start>=size: self.response(416,b'','text/plain',{'Content-Range':f'bytes */{size}'}); return
            status=206
        self.send_response(status); self.common(); self.send_header('Content-Type',{'wav':'audio/wav','mp3':'audio/mpeg','m4b':'audio/mp4','flac':'audio/flac'}.get(f.suffix[1:],'application/octet-stream')); self.send_header('Accept-Ranges','bytes'); self.send_header('Content-Length',str(end-start+1))
        if status==206:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
        if download: self.send_header('Content-Disposition',f'attachment; filename="Audiosan-{f.name}"')
        self.end_headers()
        with f.open('rb') as io:
            io.seek(start); remaining=end-start+1
            while remaining:
                chunk=io.read(min(remaining,65536))
                if not chunk: break
                self.wfile.write(chunk); remaining-=len(chunk)
    def do_POST(self):
        try:
            if not self.auth() or self.headers.get('Origin')!='http://'+self.server.host or self.headers.get('X-Audiosan-Request')!='1'  : self.js({'error':'Unauthorized local request.'},403); return
            u=urllib.parse.urlsplit(self.path)
            if u.path=='/api/recording':
                if self.headers.get('Content-Type','').split(';')[0]!='audio/wav': self.js({'error':'PCM WAV required.'},415); return
                n=int(self.headers.get('Content-Length','0'))
                if not 44<=n<=60_000_000: self.js({'error':'Recording too large or empty.'},413); return
                q=urllib.parse.parse_qs(u.query); sid=q.get('segment',[''])[0]; rev=q.get('revision',[''])[0]; tid=q.get('take',[''])[0]
                self.connection.settimeout(60)
                payload=self.rfile.read(n)
                if len(payload)!=n: raise ValueError('Incomplete recording upload.')
                with self.app.lock:
                    # Do not allow a queued inference job or mastering to race an uploaded take.
                    r=self.app.runner
                    if r.enabled or r.current or r.probe_busy or self.app.export['running'] or self.app.preview['running']: raise ValueError('Pause rendering and wait for the current operation before saving the recording.')
                    self.js(self.app.store.save_recording(sid,rev,tid,payload))
                return
            if u.path!='/api/action': self.js({'error':'Not found.'},404); return
            if self.headers.get('Content-Type','').split(';')[0]!='application/json': self.js({'error':'JSON required.'},415); return
            n=int(self.headers.get('Content-Length','0'))
            if not 1<=n<=12_000_000: self.js({'error':'Request too large or empty.'},413); return
            d=json.loads(self.rfile.read(n).decode('utf-8')); self.js(self.app.action(d))
        except (ValueError,TypeError,KeyError,RuntimeError) as e: self.js({'error':str(e)[:1000]},400)
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception as e: self.js({'error':str(e)[:1000]},500)

class LocalServer(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,app):
        super().__init__(('127.0.0.1',0),Handler); self.app=app; app.server=self; self.host=f'127.0.0.1:{self.server_port}'; self.token=secrets.token_urlsafe(32)
    @property
    def url(self): return f'http://{self.host}/launch?token={self.token}'

def open_window(url):
    if os.name=='nt':
        edges=[Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft/Edge/Application/msedge.exe',Path(os.environ.get('ProgramFiles','C:/Program Files'))/'Microsoft/Edge/Application/msedge.exe']
        for edge in edges:
            if edge.is_file():
                try: subprocess.Popen([str(edge),'--app='+url],creationflags=CREATE_NO_WINDOW); return
                except OSError: pass
    webbrowser.open(url)

class ActiveInstanceError(RuntimeError):
    """The same library is already locked by another process."""
    def __init__(self,message,url=None):
        super().__init__(message); self.url=url


def existing_session(root):
    try:
        info=json.loads((root/'session.json').read_text(encoding='utf-8'))
        if not isinstance(info,dict): return {}
        if not isinstance(info.get('url'),str) or not re.fullmatch(r'http://127\.0\.0\.1:\d+/launch\?token=[A-Za-z0-9_-]+',info['url']): return {}
        return info
    except (OSError,ValueError,TypeError): return {}


def main(root=None,open_ui=True):
    root=Path(root or data_dir()).resolve(); root.mkdir(parents=True,exist_ok=True)
    app_dir=Path(__file__).resolve().parent.parent
    lockfile=root/'instance.lock'; lockfile.touch(exist_ok=True)
    # Do not write to the lock byte while another Windows process owns it.
    lock=open(lockfile,'r+b'); lock.seek(0)
    try:
        if os.name=='nt':
            import msvcrt; msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl; fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        lock.close()
        info=existing_session(root)
        try: same_path=Path(info.get('application_dir','')).resolve()==app_dir
        except (OSError,ValueError,TypeError): same_path=False
        if info.get('version')==__version__ and same_path and info.get('url'):
            if open_ui: open_window(info['url'])
            return
        version=info.get('version') or 'an earlier or unidentified version'
        raise ActiveInstanceError(
            f'Audiosan {__version__} cannot start because {version} is already using your library.\n\n'
            'Save any recording, pause or cancel AI generation, and use Exit Audiosan in the existing window. '
            'Then run Run_Audiosan.cmd from the updated folder again. No data has been changed.\n\n'
            f'Updated application: {app_dir}\nLibrary: {root}',info.get('url'))
    app=None; server=None; session=root/'session.json'
    try:
        # Initialize the lock byte only after acquisition; keep the byte locked until exit.
        lock.seek(0); lock.write(b'\0'); lock.flush(); lock.seek(0)
        app=App(root); server=LocalServer(app)
        atomic_bytes(session,json.dumps({'url':server.url,'version':__version__,'application_dir':str(app_dir),'pid':os.getpid()}).encode('utf-8'))
        if open_ui: threading.Timer(.4,lambda:open_window(server.url)).start()
        else: print(server.url,flush=True)
        server.serve_forever(poll_interval=.3)
    finally:
        if app is not None: app.runner.close()
        if server is not None: server.server_close()
        if server is not None: session.unlink(missing_ok=True)
        lock.close()
