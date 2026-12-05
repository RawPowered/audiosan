"""Persistence, text ingestion, audio validation, and mastering. Standard library only."""
from __future__ import annotations
import array, contextlib, hashlib, json, math, os, re, shutil, sqlite3, subprocess, sys, tempfile, time, uuid, wave
from pathlib import Path

MODEL = 'Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice'
VOICES = ('Ryan','Aiden','Vivian','Serena','Uncle_Fu','Dylan','Eric','Ono_Anna','Sohee')
DEFAULT_INSTRUCT = ''
MAX_TEXT = 2_000_000
MAX_SEGMENT = 900
TARGET_SEGMENT = 480
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

def ident(): return uuid.uuid4().hex

def now(): return time.time()

def atomic_bytes(path, data):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    fd, tmp=tempfile.mkstemp(prefix='.'+path.name+'.',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f: f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        with contextlib.suppress(FileNotFoundError): os.unlink(tmp)

def atomic_json(path,obj): atomic_bytes(path,json.dumps(obj,ensure_ascii=False,indent=2).encode('utf-8'))

def data_dir():
    return Path(os.environ.get('AUDIOSAN_DATA_DIR') or (Path(os.environ.get('LOCALAPPDATA',Path.home()))/'Audiosan'/'data' if os.name=='nt' else Path.home()/'.local'/'share'/'audiosan')).resolve()

def settings_default():
    return {'python':'','model':MODEL,'device':'cuda:0','ffmpeg':shutil.which('ffmpeg') or '', 'ffprobe':shutil.which('ffprobe') or '', 'theme':'system','rate':0.16,'watts':150,'budget':0,'profile':'','voice':'Ryan','instruction':DEFAULT_INSTRUCT,'language':'English','pause_ms':350,'chapter_pause_ms':1200}

def discover_python():
    candidates=[os.environ.get('AUDIOSAN_QWEN_PYTHON',''),str(Path.home()/'LocalAI'/'Qwen-TTS'/'.venv'/'Scripts'/'python.exe'),str(Path.home()/'Qwen-TTS'/'.venv'/'Scripts'/'python.exe'),sys.executable]
    if os.name!='nt': candidates += [str(Path.home()/'Qwen-TTS/.venv/bin/python')]
    out=[]
    for c in candidates:
        if c and Path(c).is_file() and c not in out: out.append(c)
    return out

def text_chapters(text):
    """Parse paired transcript dividers, or explicit headings. Preserve original separately.
    No hidden front/back matter exclusion: import preview lists exclusions explicitly.
    """
    if not isinstance(text,str) or not text.strip() or len(text)>MAX_TEXT: raise ValueError('Provide a non-empty manuscript under 2 million characters.')
    text=text.replace('\r\n','\n').replace('\r','\n').lstrip('\ufeff')
    pat=re.compile(r'^(?:=[ \t]*){8,}\n([^\n]+)\n(?:=[ \t]*){8,}$',re.M)
    matches=list(pat.finditer(text)); result=[]; excluded=[]
    if matches:
        if text[:matches[0].start()].strip(): excluded.append({'title':'Front matter before first divider','text':text[:matches[0].start()].strip()})
        for i,m in enumerate(matches):
            title=re.sub(r'^\d{1,2}:\d{2}:\d{2}\s+','',m.group(1)).strip()
            body=text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)].strip()
            if not body: continue
            if re.search(r'^(scientific\s+)?(sources?|references?|source notes|bibliography)\b',title,re.I): excluded.append({'title':title,'text':body})
            else: result.append({'title':title[:200],'text':body})
    else:
        # Markdown headings 1/2 or conventional chapter lines; leave other material as text.
        pat=re.compile(r'^(?:#{1,2}\s+(.+?)\s*|((?:chapter|part)\s+(?:\d+|[IVXLCDM]+)\b[^\n]*|introduction|prologue|conclusion|epilogue))$',re.I|re.M)
        matches=list(pat.finditer(text))
        if matches:
            before=text[:matches[0].start()].strip()
            if before: result.append({'title':'Opening','text':before})
            for i,m in enumerate(matches):
                body=text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)].strip()
                if body: result.append({'title':(m.group(1) or m.group(2)).strip()[:200],'text':body})
        else: result=[{'title':'Manuscript','text':text.strip()}]
    if not result: raise ValueError('No readable chapter body found. Use plain text import instead.')
    if len(result)>1000: raise ValueError('Too many chapters (maximum 1,000).')
    return {'chapters':result,'excluded':excluded}

def segment_text(text, target=TARGET_SEGMENT, limit=MAX_SEGMENT):
    """Lossless modulo whitespace; never split within a word; reject oversized single token."""
    if not (50<=target<=limit<=MAX_SEGMENT): raise ValueError('Invalid segmentation limits.')
    units=[]
    for para in re.split(r'\n\s*\n',text.strip()):
        # Sentence boundaries only at whitespace; oversized units fall back to word boundaries.
        for unit in re.split(r'(?<=[.!?])\s+(?=[A-Z0-9\"“])',para.strip()):
            unit=' '.join(unit.split())
            if not unit: continue
            if len(unit)<=limit: units.append(unit); continue
            piece=''
            for word in unit.split():
                if len(word)>limit: raise ValueError('A single token is longer than the segment limit; edit the spoken text first.')
                if piece and len(piece)+len(word)+1>target: units.append(piece); piece=word
                else: piece=(piece+' '+word).strip()
            if piece: units.append(piece)
    out=[]; chunk=''
    for unit in units:
        if chunk and len(chunk)+len(unit)+1>target: out.append(chunk); chunk=unit
        else: chunk=(chunk+' '+unit).strip()
    if chunk: out.append(chunk)
    assert ' '.join(out)==' '.join(text.split())
    return out

def fingerprint(text,profile):
    return hashlib.sha256(json.dumps([text,profile],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def text_revision(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()

def human_fingerprint(text):
    return fingerprint(text,{'source':'human'})

def validate_profile(p):
    if not isinstance(p,dict): raise ValueError('Invalid voice profile.')
    voice=p.get('voice','Ryan'); lang=p.get('language','English'); instruct=p.get('instruction','')
    if voice not in VOICES or lang not in ('English','Auto','Chinese','Japanese','Korean','German','French','Russian','Portuguese','Spanish','Italian') or not isinstance(instruct,str) or len(instruct)>2000: raise ValueError('Invalid voice, language or delivery instruction.')
    return {'voice':voice,'language':lang,'instruction':instruct}

def read_wave(path, samples=0):
    """PCM WAV validation plus optional sampled waveform. No dependency on GPU runtime."""
    with wave.open(str(path),'rb') as w:
        n=w.getnframes(); sr=w.getframerate(); channels=w.getnchannels(); width=w.getsampwidth()
        if channels!=1 or width!=2 or not (8000<=sr<=96000) or n<sr//5 or n>sr*600: raise ValueError('Invalid mono PCM16 speech audio.')
        total=0; peak=0; clipped=0; energy=0; peaks=[]; bucket=max(1,math.ceil(n/samples)) if samples else n+1; acc=0; pos=0
        while True:
            b=w.readframes(65536)
            if not b: break
            if len(b)%2: raise ValueError('Truncated PCM data.')
            values=array.array('h'); values.frombytes(b)
            if sys.byteorder=='big': values.byteswap()
            total+=len(values)
            for v in values:
                a=abs(v); peak=max(peak,a); clipped+=a>=32760; energy+=v*v
                if samples:
                    acc=max(acc,a); pos+=1
                    if pos>=bucket: peaks.append(round(acc/32768,4)); pos=0; acc=0
        if total!=n: raise ValueError('Truncated WAV file.')
        if samples and pos: peaks.append(round(acc/32768,4))
        if peak<100 or math.sqrt(energy/n)<10: raise ValueError('Empty or near-silent audio.')
        return {'seconds':round(n/sr,6),'frames':n,'sample_rate':sr,'peak_dbfs':round(20*math.log10(peak/32768),2),'clipped_samples':clipped,'rms_dbfs':round(20*math.log10(math.sqrt(energy/n)/32768),2),'waveform':peaks}

class Store:
    def __init__(self,root):
        self.root=Path(root).resolve(); self.root.mkdir(parents=True,exist_ok=True)
        self.db=self.root/'library.sqlite3'; self.settings_path=self.root/'settings.json'
        with self.conn() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,title TEXT NOT NULL,created REAL NOT NULL, profile TEXT NOT NULL, model TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS chapters(id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id), position INTEGER NOT NULL,title TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS segments(id TEXT PRIMARY KEY, chapter TEXT NOT NULL REFERENCES chapters(id),position INTEGER NOT NULL,original TEXT NOT NULL,spoken TEXT NOT NULL,active_take TEXT,approved INTEGER DEFAULT 0,error TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS takes(id TEXT PRIMARY KEY, segment TEXT NOT NULL REFERENCES segments(id),fingerprint TEXT NOT NULL,path TEXT NOT NULL,seconds REAL NOT NULL,metadata TEXT NOT NULL,created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),segment TEXT NOT NULL REFERENCES segments(id), status TEXT NOT NULL, text TEXT NOT NULL, profile TEXT NOT NULL, fingerprint TEXT NOT NULL, error TEXT DEFAULT '',created REAL NOT NULL,updated REAL NOT NULL,kind TEXT NOT NULL DEFAULT 'render',gpu_wh REAL DEFAULT 0,wall_seconds REAL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS exports(id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),format TEXT NOT NULL,path TEXT NOT NULL,metadata TEXT NOT NULL,created REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS job_status ON jobs(status,created);
            ''')
            c.execute("UPDATE jobs SET status='interrupted',error='Application stopped before this segment committed',updated=? WHERE status='running'",(now(),))
    @contextlib.contextmanager
    def conn(self):
        c=sqlite3.connect(self.db,timeout=15); c.row_factory=sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA journal_mode=WAL'); c.execute('PRAGMA busy_timeout=15000')
        try:
            yield c; c.commit()
        except BaseException: c.rollback(); raise
        finally: c.close()
    def settings(self):
        s=settings_default()
        if self.settings_path.exists():
            s.update(json.loads(self.settings_path.read_text('utf-8')))
        return s
    def save_settings(self,changes):
        s=self.settings(); allowed=set(settings_default()); s.update({k:v for k,v in changes.items() if k in allowed})
        for k in ('python','model','device','ffmpeg','ffprobe','theme','profile','voice','instruction','language'):
            if not isinstance(s[k],str) or len(s[k])>2000: raise ValueError('Invalid setting: '+k)
        if s['theme'] not in ('system','light','dark') or s['device'] not in ('cuda:0','cpu'): raise ValueError('Invalid theme or device.')
        validate_profile(s)
        for k,lo,hi in [('rate',0,10),('watts',0,2000),('budget',0,1000),('pause_ms',0,5000),('chapter_pause_ms',0,10000)]:
            s[k]=float(s[k]);
            if not math.isfinite(s[k]) or not lo<=s[k]<=hi: raise ValueError('Invalid setting: '+k)
        atomic_json(self.settings_path,s); return s
    def list_projects(self):
        with self.conn() as c:
            rows=c.execute('''SELECT p.id,p.title,p.created,count(s.id) total,sum(CASE WHEN s.active_take IS NOT NULL THEN 1 ELSE 0 END) rendered,sum(s.approved) approved FROM projects p LEFT JOIN chapters ch ON ch.project=p.id LEFT JOIN segments s ON s.chapter=ch.id GROUP BY p.id ORDER BY p.created DESC''').fetchall()
            return [dict(r) for r in rows]
    def create_project(self,title,text,mode='chapters',include_excluded=False):
        if not isinstance(title,str) or not title.strip() or len(title)>200: raise ValueError('Enter a book title (up to 200 characters).')
        parsed=text_chapters(text) if mode=='chapters' else {'chapters':[{'title':'Manuscript','text':text.strip()}],'excluded':[]}
        if not text.strip() or len(text)>MAX_TEXT: raise ValueError('Invalid manuscript size.')
        if include_excluded and parsed['excluded']: parsed['chapters']+=parsed['excluded']
        prepared=[(x['title'],segment_text(x['text'])) for x in parsed['chapters']]; pid=ident(); cfg=self.settings(); prof=validate_profile(cfg)
        folder=self.root/'projects'/pid; folder.mkdir(parents=True)
        try:
            atomic_bytes(folder/'original.txt',text.encode('utf-8')); atomic_json(folder/'import.json',{'mode':mode,'excluded':parsed['excluded'],'included_excluded':include_excluded})
            with self.conn() as c:
                c.execute('INSERT INTO projects(id,title,created,profile,model) VALUES(?,?,?,?,?)',(pid,title.strip(),now(),json.dumps(prof),cfg['model']))
                for pos,(title,segments) in enumerate(prepared):
                    ch=ident(); c.execute('INSERT INTO chapters VALUES(?,?,?,?)',(ch,pid,pos,title))
                    for ix,seg in enumerate(segments): c.execute('INSERT INTO segments(id,chapter,position,original,spoken) VALUES(?,?,?,?,?)',(ident(),ch,ix,seg,seg))
        except BaseException: shutil.rmtree(folder,ignore_errors=True); raise
        return pid
    def project(self,pid):
        with self.conn() as c:
            row=c.execute('SELECT * FROM projects WHERE id=?',(pid,)).fetchone()
            if not row: raise ValueError('Project not found.')
            p=dict(row); p['profile']=json.loads(p['profile']); p['chapters']=[]
            # Read-only inventory of the matching human takes, even when an AI take is active.
            humans={}
            for t in c.execute("SELECT t.* FROM takes t JOIN segments s ON s.id=t.segment JOIN chapters ch ON ch.id=s.chapter WHERE ch.project=? ORDER BY t.created DESC,t.id DESC",(pid,)):
                meta=json.loads(t['metadata'])
                if meta.get('source')=='human': humans.setdefault(t['segment'],[]).append(t)
            for ch in c.execute('SELECT * FROM chapters WHERE project=? ORDER BY position',(pid,)).fetchall():
                d=dict(ch); d['segments']=[dict(x) for x in c.execute('''SELECT s.*,t.seconds,t.metadata FROM segments s LEFT JOIN takes t ON t.id=s.active_take WHERE s.chapter=? ORDER BY s.position''',(ch['id'],))]
                for s in d['segments']:
                    if s['metadata']: s['metadata']=json.loads(s['metadata'])
                    s['text_revision']=text_revision(s['spoken'])
                    candidates=[t for t in humans.get(s['id'],[]) if t['fingerprint']==human_fingerprint(s['spoken'])]
                    s['has_matching_human']=bool(candidates)
                    s['human_take']=None
                    # Prefer the user's selected human take. Otherwise recover the latest
                    # current-text human recording from history, without changing the active take.
                    candidates.sort(key=lambda t:t['id']!=s['active_take'])
                    for t in candidates:
                        path=(self.root/t['path']).resolve()
                        if not path.is_relative_to(self.root/'projects') or not path.is_file(): continue
                        s['human_take']={'id':t['id'],'seconds':t['seconds'],'active':t['id']==s['active_take'],'approved':bool(s['approved'] and t['id']==s['active_take'])}
                        break
                p['chapters'].append(d)
            p['exports']=[dict(x) for x in c.execute('SELECT * FROM exports WHERE project=? ORDER BY created DESC',(pid,))]
            for e in p['exports']: e['metadata']=json.loads(e['metadata'])
            return p
    def get_segment(self,sid):
        with self.conn() as c:
            row=c.execute('''SELECT s.*,ch.project,p.profile,p.model FROM segments s JOIN chapters ch ON ch.id=s.chapter JOIN projects p ON p.id=ch.project WHERE s.id=?''',(sid,)).fetchone()
            if not row: raise ValueError('Segment not found.')
            return dict(row)
    def _idle_segment(self,c,sid):
        if c.execute("SELECT 1 FROM jobs WHERE segment=? AND status IN ('queued','running')",(sid,)).fetchone(): raise ValueError('Pause/cancel pending renders before editing this segment.')
    def edit_segment(self,sid,spoken):
        if not isinstance(spoken,str) or not spoken.strip() or len(spoken)>MAX_SEGMENT: raise ValueError(f'Spoken passage must be 1-{MAX_SEGMENT} characters.')
        with self.conn() as c:
            self._idle_segment(c,sid); row=c.execute('SELECT * FROM segments WHERE id=?',(sid,)).fetchone()
            if not row: raise ValueError('Segment not found.')
            if row['spoken']!=spoken.strip(): c.execute('UPDATE segments SET spoken=?,active_take=NULL,approved=0,error=\'\' WHERE id=?',(spoken.strip(),sid))
    def profile(self,pid,profile,model):
        p=validate_profile(profile)
        if not isinstance(model,str) or not model.strip(): raise ValueError('Select a model.')
        with self.conn() as c:
            row=c.execute('SELECT profile,model FROM projects WHERE id=?',(pid,)).fetchone()
            if not row: raise ValueError('Project not found.')
            if json.loads(row['profile'])==p and row['model']==model: return
            if c.execute("SELECT 1 FROM jobs WHERE project=? AND status IN ('queued','running')",(pid,)).fetchone(): raise ValueError('Cancel pending renders before changing the narrator.')
            c.execute('UPDATE projects SET profile=?,model=? WHERE id=?',(json.dumps(p),model,pid))
            # Human recordings depend on the spoken text, not the AI voice/model.
            rows=c.execute('SELECT s.id,t.metadata FROM segments s JOIN chapters ch ON ch.id=s.chapter LEFT JOIN takes t ON t.id=s.active_take WHERE ch.project=?',(pid,)).fetchall()
            for item in rows:
                if not item['metadata'] or json.loads(item['metadata']).get('source')!='human':
                    c.execute('UPDATE segments SET active_take=NULL,approved=0 WHERE id=?',(item['id'],))
    def enqueue(self,pid,scope='book',selected=None,force=False):
        p=self.project(pid); profile=p['profile']|{'model':p['model']}; ids=[]
        if not profile['model']: raise ValueError('Choose a local model in setup.')
        with self.conn() as c:
            for ch in p['chapters']:
                if scope=='chapter' and ch['id']!=selected: continue
                for s in ch['segments']:
                    if scope=='segment' and s['id']!=selected: continue
                    if scope not in ('book','chapter','segment'): raise ValueError('Invalid render scope.')
                    if s['approved'] or s['has_matching_human']: continue
                    if s['active_take'] and not force: continue
                    if c.execute("SELECT 1 FROM jobs WHERE segment=? AND status IN ('queued','running')",(s['id'],)).fetchone(): continue
                    j=ident(); t=now(); h=fingerprint(s['spoken'],profile)
                    c.execute('INSERT INTO jobs(id,project,segment,status,text,profile,fingerprint,created,updated) VALUES(?,?,?,?,?,?,?,?,?)',(j,pid,s['id'],'queued',s['spoken'],json.dumps(profile),h,t,t)); ids.append(j)
        return ids
    def jobs(self,pid=None):
        with self.conn() as c:
            rows=c.execute('''SELECT j.id,j.project,j.segment,j.status,j.error,j.created,j.updated,j.gpu_wh,j.wall_seconds,ch.title chapter,s.position FROM jobs j JOIN segments s ON s.id=j.segment JOIN chapters ch ON ch.id=s.chapter '''+('WHERE j.project=? ' if pid else '')+'ORDER BY j.created DESC LIMIT 2000',(pid,) if pid else ()).fetchall(); return [dict(x) for x in rows]
    def claim(self):
        with self.conn() as c:
            c.execute('BEGIN IMMEDIATE')
            while True:
                j=c.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created,id LIMIT 1").fetchone()
                if not j: return None
                s=c.execute('SELECT spoken,approved FROM segments WHERE id=?',(j['segment'],)).fetchone()
                protected=s and (s['approved'] or c.execute('SELECT 1 FROM takes WHERE segment=? AND fingerprint=?',(j['segment'],human_fingerprint(s['spoken']))).fetchone())
                if protected:
                    c.execute("UPDATE jobs SET status='cancelled',error='Protected saved narration; AI job skipped',updated=? WHERE id=?",(now(),j['id']))
                    continue
                c.execute("UPDATE jobs SET status='running',updated=? WHERE id=?",(now(),j['id'])); return dict(j)
    def fail(self,j,error,seconds=0,gpu_wh=0):
        with self.conn() as c:
            c.execute("UPDATE jobs SET status='failed',error=?,updated=?,wall_seconds=?,gpu_wh=? WHERE id=?",(str(error)[:1200],now(),seconds,gpu_wh,j['id']))
            c.execute('UPDATE segments SET error=? WHERE id=?',(str(error)[:1200],j['segment']))
    def finish(self,j,temp,seconds=0,gpu_wh=0):
        info=read_wave(temp); tid=ident(); path=Path('projects')/j['project']/'audio'/f'{tid}.wav'; dest=self.root/path; dest.parent.mkdir(parents=True,exist_ok=True)
        os.replace(temp,dest)
        try:
            with self.conn() as c:
                row=c.execute('SELECT status FROM jobs WHERE id=?',(j['id'],)).fetchone()
                if not row or row['status']!='running': raise ValueError('Job no longer running.')
                s=c.execute('SELECT s.spoken,s.approved,p.profile,p.model FROM segments s JOIN chapters ch ON ch.id=s.chapter JOIN projects p ON p.id=ch.project WHERE s.id=?',(j['segment'],)).fetchone()
                h=fingerprint(s['spoken'],json.loads(s['profile'])|{'model':s['model']})
                if h!=j['fingerprint'] or s['approved']: raise ValueError('Segment changed while rendering.')
                if c.execute('SELECT 1 FROM takes WHERE segment=? AND fingerprint=?',(j['segment'],human_fingerprint(s['spoken']))).fetchone():
                    raise ValueError('Human recording protected. AI result was not activated.')
                info['source']='ai'; info['gpu_wh']=gpu_wh; info['wall_seconds']=seconds
                c.execute('INSERT INTO takes VALUES(?,?,?,?,?,?,?)',(tid,j['segment'],j['fingerprint'],str(path),info['seconds'],json.dumps(info),now()))
                c.execute("UPDATE segments SET active_take=?,approved=0,error='' WHERE id=?",(tid,j['segment']))
                c.execute("UPDATE jobs SET status='complete',updated=?,wall_seconds=?,gpu_wh=?,error='' WHERE id=?",(now(),seconds,gpu_wh,j['id']))
        except BaseException: dest.unlink(missing_ok=True); raise
        return tid
    def save_recording(self,sid,revision,tid,audio):
        # Raw PCM is validated before a take is made active. Repeated uploads of
        # the identical take ID and payload are idempotent (e.g. a lost response).
        if not all(isinstance(x,str) and re.fullmatch(p,x) for x,p in ((sid,r'[a-f0-9]{32}'),(tid,r'[a-f0-9]{32}'),(revision,r'[a-f0-9]{64}'))):
            raise ValueError('Invalid recording identifier or text revision.')
        if not isinstance(audio,bytes) or not 44<=len(audio)<=60_000_000:
            raise ValueError('Invalid recording size.')
        digest=hashlib.sha256(audio).hexdigest()
        with self.conn() as c:
            c.execute('BEGIN IMMEDIATE')
            prev=c.execute('SELECT * FROM takes WHERE id=?',(tid,)).fetchone()
            if prev:
                meta=json.loads(prev['metadata'])
                if prev['segment']==sid and meta.get('source')=='human' and meta.get('audio_sha256')==digest and meta.get('text_revision')==revision:
                    return {'id':tid,'info':meta,'duplicate':True}
                raise ValueError('Recording identifier already used.')
            self._idle_segment(c,sid)
            s=c.execute('SELECT s.spoken,s.approved,ch.project FROM segments s JOIN chapters ch ON ch.id=s.chapter WHERE s.id=?',(sid,)).fetchone()
            if not s: raise ValueError('Passage not found.')
            if s['approved']: raise ValueError('Unlock the approved take before recording a replacement.')
            if text_revision(s['spoken'])!=revision: raise ValueError('The passage text changed. Save the recording separately or record the updated passage.')
            path=Path('projects')/s['project']/'audio'/f'{tid}.wav'; dest=self.root/path
            dest.parent.mkdir(parents=True,exist_ok=True)
            try:
                atomic_bytes(dest,audio)
                try: info=read_wave(dest)
                except (wave.Error,EOFError) as e: raise ValueError('Invalid PCM WAV recording.') from e
                if info['seconds']>300.01: raise ValueError('Maximum recording length is five minutes per passage.')
                info.update(source='human',audio_sha256=digest,text_revision=revision)
                c.execute('INSERT INTO takes VALUES(?,?,?,?,?,?,?)',(tid,sid,human_fingerprint(s['spoken']),str(path),info['seconds'],json.dumps(info),now()))
                c.execute("UPDATE segments SET active_take=?,approved=0,error='' WHERE id=?",(tid,sid))
                c.commit()
            except BaseException:
                dest.unlink(missing_ok=True); raise
        return {'id':tid,'info':info,'duplicate':False}
    def retry(self,pid):
        # Requeue current missing segments, not stale historical job payloads.
        return self.enqueue(pid)
    def cancel_pending(self):
        with self.conn() as c: c.execute("UPDATE jobs SET status='cancelled',updated=? WHERE status='queued'",(now(),))
    def approve(self,sid,value):
        with self.conn() as c:
            self._idle_segment(c,sid); row=c.execute('SELECT active_take FROM segments WHERE id=?',(sid,)).fetchone()
            if not row or not row['active_take']: raise ValueError('Render this passage before approving it.')
            c.execute('UPDATE segments SET approved=? WHERE id=?',(int(bool(value)),sid))
    def takes(self,sid):
        with self.conn() as c: return [dict(x) for x in c.execute('SELECT * FROM takes WHERE segment=? ORDER BY created DESC',(sid,))]
    def select_take(self,sid,tid):
        with self.conn() as c:
            self._idle_segment(c,sid); s=c.execute('SELECT s.spoken,s.approved,p.profile,p.model FROM segments s JOIN chapters ch ON ch.id=s.chapter JOIN projects p ON p.id=ch.project WHERE s.id=?',(sid,)).fetchone(); t=c.execute('SELECT * FROM takes WHERE id=? AND segment=?',(tid,sid)).fetchone()
            if not s or not t or s['approved']: raise ValueError('Unlock the passage before selecting a take.')
            expected=human_fingerprint(s['spoken']) if json.loads(t['metadata']).get('source')=='human' else fingerprint(s['spoken'],json.loads(s['profile'])|{'model':s['model']})
            if t['fingerprint']!=expected: raise ValueError('This take belongs to another text or narrator revision.')
            c.execute('UPDATE segments SET active_take=?,approved=0,error=\'\' WHERE id=?',(tid,sid))
    def file_for(self,kind,id):
        if kind not in ('takes','exports') or not re.fullmatch(r'[a-f0-9]{32}',id): raise ValueError('Invalid file identifier.')
        with self.conn() as c:
            r=c.execute('SELECT path FROM '+kind+' WHERE id=?',(id,)).fetchone()
        if not r: raise ValueError('File not found.')
        path=(self.root/r['path']).resolve()
        if not path.is_relative_to(self.root/'projects') or not path.is_file(): raise ValueError('File missing.')
        return path
    def metrics(self,pid=None):
        with self.conn() as c:
            row=c.execute('SELECT COALESCE(sum(gpu_wh),0) gpu_wh,COALESCE(sum(wall_seconds),0) wall_seconds FROM jobs '+('WHERE project=?' if pid else ''),(pid,) if pid else ()).fetchone(); return dict(row)

def ffmeta_escape(s): return str(s).replace('\\','\\\\').replace('\n',' ').replace('=','\\=').replace(';','\\;').replace('#','\\#')

def run_checked(args,timeout=7200):
    p=subprocess.run([str(x) for x in args],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace',timeout=timeout,creationflags=CREATE_NO_WINDOW)
    if p.returncode: raise RuntimeError((p.stderr or p.stdout or 'Audio command failed')[-1400:])
    return p

def export_selection(p,source='active',scope='book',selected=None,approved_only=False,allow_partial=False):
    """Select existing immutable takes. Never synthesize or change active/approved state."""
    if source not in ('human','active','ai'): raise ValueError('Choose an explicit narration source.')
    if scope not in ('book','chapter','through','segment'): raise ValueError('Invalid export scope.')
    chapters=p['chapters']; found=False; result=[]; omissions=[]; total=0; recovered=0
    for ch in chapters:
        if scope=='chapter' and ch['id']!=selected: continue
        lst=[]
        for s in ch['segments']:
            if scope=='segment' and s['id']!=selected: continue
            found=True; total+=1
            meta=s['metadata'] or {}; chosen=None
            if source=='human': chosen=s.get('human_take')
            elif s['active_take'] and (source=='active' or meta.get('source')!='human'):
                chosen={'id':s['active_take'],'seconds':s['seconds'],'active':True,'approved':bool(s['approved'])}
            if not chosen or (approved_only and not chosen['approved']):
                omissions.append({'chapter':ch['title'],'passage':s['position']+1,'reason':'No matching saved take' if not chosen else 'Take not approved'}); continue
            is_human=source=='human' or meta.get('source')=='human'
            if not chosen['active']: recovered+=1
            lst.append({'segment':s['id'],'take':chosen['id'],'source':'human' if is_human else 'ai','approved':chosen['approved']})
        if lst: result.append((ch['title'],lst))
        if scope=='through' and ch['id']==selected: break
    if scope=='through' and not any(ch['id']==selected for ch in chapters): raise ValueError('Selected chapter is not in this book.')
    if not found: raise ValueError('No passages in selected export scope.')
    if omissions and not allow_partial:
        first=omissions[0]; raise ValueError(f"{len(omissions)} of {total} passages are missing a matching {'approved ' if approved_only else ''}take. First: {first['chapter']}, passage {first['passage']}. Record/review it, or explicitly select a partial preview.")
    if not result: raise ValueError('No matching saved audio to export.')
    return result,{'source':source,'scope':scope,'selected':selected,'total_passages':total,'included_passages':total-len(omissions),'omitted_passages':omissions,'partial':bool(omissions),'preview':scope!='book' or bool(omissions),'recovered_human_takes':recovered,'approved_only':bool(approved_only),'take_ids':[t['take'] for _,lst in result for t in lst],'human_passages':sum(t['source']=='human' for _,lst in result for t in lst),'ai_passages':sum(t['source']=='ai' for _,lst in result for t in lst)}

def master_book(store,pid,fmt,approved_only=False,source='active',scope='book',selected=None,allow_partial=False,selection_snapshot=None):
    if fmt not in ('wav','mp3','m4b','flac'): raise ValueError('Unsupported output format.')
    p=store.project(pid); settings=store.settings(); ffmpeg=settings['ffmpeg']; ffprobe=settings['ffprobe']; sr=None; chapters=[]; clipped=0
    if not ffmpeg or not ffprobe: raise ValueError('Configure FFmpeg and FFprobe in Setup before exporting.')
    selection,selection_report=selection_snapshot if selection_snapshot is not None else export_selection(p,source,scope,selected,approved_only,allow_partial)
    for title,takes in selection:
        lst=[]
        for take in takes:
            path=store.file_for('takes',take['take']); info=read_wave(path)
            sr=max(sr or 0,info['sample_rate'])
            clipped+=info['clipped_samples']; lst.append((path,info))
        chapters.append((title,lst))
    if not chapters or sr is None: raise ValueError('Nothing to export.')
    export_title=p['title']+(' — preview' if selection_report['preview'] else '')
    eid=ident(); folder=store.root/'projects'/pid/'exports'; folder.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='master-',dir=folder) as temp:
        temp=Path(temp); raw=temp/'assembled.wav'; metadata=temp/'chapters.ffmeta'; marks=[]; frames=0
        pause=round(settings['pause_ms']*sr/1000); chapter_pause=round(settings['chapter_pause_ms']*sr/1000)
        with wave.open(str(raw),'wb') as out:
            out.setparams((1,2,sr,0,'NONE','not compressed'))
            for ci,(title,lst) in enumerate(chapters):
                start=frames
                for ix,(path,info) in enumerate(lst):
                    # Preserve raw takes; resample only a temporary assembly copy when needed.
                    if info['sample_rate']!=sr:
                        converted=temp/'resampled.wav'
                        run_checked([ffmpeg,'-hide_banner','-loglevel','error','-y','-i',path,'-ac','1','-ar',str(sr),'-c:a','pcm_s16le',converted],timeout=120)
                        path=converted
                    with wave.open(str(path),'rb') as w:
                        while True:
                            b=w.readframes(65536)
                            if not b: break
                            out.writeframesraw(b); frames+=len(b)//2
                    pad=chapter_pause if ix==len(lst)-1 and ci<len(chapters)-1 else pause if ix<len(lst)-1 else 0
                    if pad: out.writeframesraw(b'\0'*(2*pad)); frames+=pad
                marks.append((title,start,frames))
        lines=[';FFMETADATA1','title='+ffmeta_escape(export_title)]
        for title,start,end in marks: lines+=['[CHAPTER]',f'TIMEBASE=1/{sr}',f'START={start}',f'END={end}','title='+ffmeta_escape(title)]
        metadata.write_text('\n'.join(lines)+'\n',encoding='utf-8')
        first=run_checked([ffmpeg,'-hide_banner','-nostats','-i',raw,'-af','loudnorm=I=-19:TP=-2:LRA=7:print_format=json','-f','null','-'])
        m=re.search(r'\{\s*"input_i".*?\}',first.stderr,re.S)
        if not m: raise RuntimeError('Could not measure audio loudness.')
        values=json.loads(m.group()); keys=['input_i','input_tp','input_lra','input_thresh','target_offset']
        if not all(math.isfinite(float(values[k])) for k in keys): raise ValueError('Invalid loudness measurements.')
        filt='loudnorm=I=-19:TP=-2:LRA=7:linear=true:'+':'.join(k+'='+values[v] for k,v in zip(['measured_I','measured_TP','measured_LRA','measured_thresh','offset'],keys))+',aresample=44100'
        output=temp/('book.'+fmt); cmd=[ffmpeg,'-hide_banner','-nostats','-y','-i',raw,'-i',metadata,'-map','0:a:0','-map_metadata','1','-map_chapters','1','-af',filt,'-ac','1','-ar','44100']
        cmd+= {'wav':['-c:a','pcm_s16le'],'mp3':['-c:a','libmp3lame','-b:a','128k'],'m4b':['-c:a','aac','-b:a','96k','-movflags','+faststart','-f','mp4'],'flac':['-c:a','flac']}[fmt]
        run_checked(cmd+[output]); run_checked([ffmpeg,'-v','error','-i',output,'-f','null','-'])
        probe=json.loads(run_checked([ffprobe,'-v','error','-show_format','-show_chapters','-show_streams','-of','json',output]).stdout)
        duration=float(probe['format']['duration']); expected=frames/sr
        if abs(duration-expected)>max(.5,expected*.002): raise ValueError('Export duration differs from assembled audio.')
        if fmt=='m4b' and len(probe.get('chapters',[]))!=len(marks): raise ValueError('M4B chapter metadata missing or incomplete.')
        second=run_checked([ffmpeg,'-hide_banner','-nostats','-i',output,'-af','loudnorm=I=-19:TP=-2:LRA=7:print_format=json','-f','null','-']); mo=re.search(r'\{\s*"input_i".*?\}',second.stderr,re.S); measured=json.loads(mo.group()) if mo else {}
        final=folder/(eid+'.'+fmt); os.replace(output,final)
        report={'seconds':duration,'chapters':len(marks),'markers_embedded':len(probe.get('chapters',[])),'lufs':measured.get('input_i'),'true_peak':measured.get('input_tp'),'source_clipped_samples':clipped,'target_lufs':-19,'target_true_peak':-2,'review_required':True,**selection_report}
        report['target_met']=bool(measured) and abs(float(measured['input_i'])+19)<=1 and float(measured['input_tp'])<=-1.8
        atomic_json(folder/(eid+'.chapters.json'),{'title':export_title,'sample_rate':sr,'chapters':[{'title':title,'start_seconds':start/sr,'end_seconds':end/sr} for title,start,end in marks],**report})
        with store.conn() as c: c.execute('INSERT INTO exports VALUES(?,?,?,?,?,?)',(eid,pid,fmt,str(final.relative_to(store.root)),json.dumps(report),now()))
        return eid,report
