import array, contextlib, http.cookiejar, json, math, os, shutil, sys, tempfile, threading, time, unittest, urllib.error, urllib.request, wave
from pathlib import Path
from audiosan.core import Store, text_chapters, segment_text, read_wave, master_book, fingerprint, MODEL
from audiosan.runtime import Runner,Worker
from audiosan.server import App,LocalServer

FIXTURE=Path(__file__).with_name('fixture_worker.py')
def pcm(p,rate=24000,secs=4,silent=False):
    v=array.array('h',(0 if silent else round(6000*math.sin(2*math.pi*210*i/rate)*(.5+.5*abs(math.sin(i/rate*3))) ) for i in range(rate*secs)))
    if sys.byteorder=='big': v.byteswap()
    with wave.open(str(p),'wb') as w:w.setparams((1,2,rate,0,'NONE','not compressed'));w.writeframes(v.tobytes())

def wait_for(pred,timeout=15):
    t=time.monotonic()+timeout
    while time.monotonic()<t:
        if pred():return
        time.sleep(.05)
    raise AssertionError('Timed out')

class DummyGPU:
    def snapshot(self): return {'gpu':None,'wh':0,'observed_seconds':0}
    def close(self): pass

class CoreTests(unittest.TestCase):
    def setUp(self): self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.s=Store(self.root)
    def tearDown(self): self.tmp.cleanup()
    def test_parser_transcript(self):
        source='Header\n\n========\n00:00:00  Welcome\n========\n\nHello there.\n========\n00:01:00  Chapter One\n========\n\nA second chapter.\n========\nSOURCE NOTES (not narrated)\n= = = = = = = =\n\nReference.'
        r=text_chapters(source);self.assertEqual([c['title'] for c in r['chapters']],['Welcome','Chapter One']);self.assertEqual([c['title'] for c in r['excluded']],['Front matter before first divider','SOURCE NOTES (not narrated)']);self.assertEqual(r['chapters'][1]['text'],'A second chapter.')
        p=self.s.create_project('Book',source);self.assertEqual((self.root/'projects'/p/'original.txt').read_text(),source);self.assertEqual(len(self.s.project(p)['chapters']),2)
    def test_segmentation_lossless(self):
        text=('A complete sentence with ordinary words. Another sentence.\n\n'*200)+'End.'; out=segment_text(text);self.assertEqual(' '.join(out),' '.join(text.split()));self.assertTrue(all(0<len(x)<=900 for x in out));self.assertGreater(len(out),10)
        with self.assertRaises(ValueError): segment_text('x'*901)
    def test_persistence_and_regenerate(self):
        p=self.s.create_project('Book','# Chapter one\nHello world.\n# Chapter two\nAnother chapter.'); a=self.s.project(p);one,two=[ch['segments'][0]['id'] for ch in a['chapters']]
        self.assertEqual(len(self.s.enqueue(p)),2);self.assertEqual(self.s.enqueue(p),[]);j=self.s.claim();file=self.root/'x.wav';pcm(file);take=self.s.finish(j,file);j2=self.s.claim();pcm(file);take2=self.s.finish(j2,file)
        self.s.approve(one,True);self.assertEqual(self.s.enqueue(p,'segment',one,True),[]);self.s.approve(one,False);self.s.edit_segment(one,'New speech.');self.assertEqual(self.s.project(p)['chapters'][1]['segments'][0]['active_take'],take2);self.assertIsNone(self.s.project(p)['chapters'][0]['segments'][0]['active_take']);self.assertEqual(len(self.s.takes(one)),1);self.assertTrue(self.s.file_for('takes',take).is_file());self.assertEqual(len(self.s.enqueue(p)),1);self.assertEqual(self.s.claim()['segment'],one)
        # Simulate interruption by reopening persistent store.
        s2=Store(self.root);self.assertIn('interrupted',[j['status'] for j in s2.jobs(p)]);self.assertEqual(len(s2.retry(p)),1)
    def test_stale_take_rejected_and_invalid_wave(self):
        p=self.s.create_project('Book','Text.');sid=self.s.project(p)['chapters'][0]['segments'][0]['id'];self.s.enqueue(p);j=self.s.claim();f=self.root/'a.wav';pcm(f);tid=self.s.finish(j,f);self.s.edit_segment(sid,'Changed.');
        with self.assertRaises(ValueError):self.s.select_take(sid,tid)
        pcm(f,silent=True)
        with self.assertRaises(ValueError):read_wave(f)
        f.write_bytes(b'not a wave')
        with self.assertRaises(Exception):read_wave(f)
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
    def test_all_export_formats(self):
        p=self.s.create_project('Book','# Opening\nWelcome.\n# Ending\nGoodbye.');self.s.enqueue(p)
        while (j:=self.s.claim()):
            f=self.root/'tmp.wav';pcm(f);self.s.finish(j,f);self.s.approve(j['segment'],True)
        for fmt in ('wav','flac','mp3','m4b'):
            eid,r=master_book(self.s,p,fmt,True);self.assertTrue(self.s.file_for('exports',eid).exists());self.assertEqual(r['chapters'],2);self.assertAlmostEqual(r['seconds'],9.2,delta=.2);self.assertIsNotNone(r['lufs']);self.assertIsNotNone(r['true_peak']);self.assertGreater(float(r['lufs']),-23)
            if fmt=='m4b':self.assertEqual(r['markers_embedded'],2)
    def test_worker_queue_recovery(self):
        self.s.save_settings({'python':sys.executable}); p=self.s.create_project('Book','First passage.'); self.s.enqueue(p); r=Runner(self.s,Worker(self.root/'logs',FIXTURE),DummyGPU())
        try:
            r.start();wait_for(lambda:any(j['status']=='complete' for j in self.s.jobs(p))); self.assertTrue(self.s.project(p)['chapters'][0]['segments'][0]['active_take']);r.pause();wait_for(lambda:not r.current)
            bad=self.s.create_project('Failure','FAIL this controlled fixture.');self.s.enqueue(bad);r.start();wait_for(lambda:any(j['status']=='failed' for j in self.s.jobs(bad)));self.assertFalse(r.enabled);self.assertIsNone(self.s.project(bad)['chapters'][0]['segments'][0]['active_take'])
        finally:r.close()
    def test_http_auth_and_range(self):
        runner=Runner(self.s,Worker(self.root/'logs',FIXTURE),DummyGPU());app=App(self.root,runner);server=LocalServer(app);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();base='http://'+server.host
        try:
            with self.assertRaises(urllib.error.HTTPError) as err:urllib.request.urlopen(base+'/api/state')
            self.assertEqual(err.exception.code,403)
            opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()));opener.open(server.url).read();self.assertEqual(json.loads(opener.open(base+'/api/health').read()),{'ok':True})
            def post(d,origin=base):return json.loads(opener.open(urllib.request.Request(base+'/api/action',json.dumps(d).encode(),{'Content-Type':'application/json','Origin':origin,'X-Audiosan-Request':'1'})).read())
            with self.assertRaises(urllib.error.HTTPError) as err:post({'action':'inspect','text':'Hello.'},'http://example.com')
            self.assertEqual(err.exception.code,403); self.assertEqual(post({'action':'inspect','text':'Hello.'})['chapters'][0]['words'],1)
            p=post({'action':'create','title':'Fixture','text':'Hello.'})['id'];app.store.enqueue(p);job=app.store.claim();f=self.root/'f.wav';pcm(f);tid=app.store.finish(job,f)
            response=opener.open(urllib.request.Request(base+'/media/takes/'+tid,headers={'Range':'bytes=0-31'}));self.assertEqual(response.status,206);self.assertEqual(len(response.read()),32)
            self.assertEqual(len(json.loads(opener.open(base+'/api/project?id='+p).read())['chapters']),1)
        finally:server.shutdown();server.server_close();runner.close();thread.join(2)

if __name__=='__main__':unittest.main()
