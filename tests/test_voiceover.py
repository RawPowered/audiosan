"""Human take storage, authorization, revision binding and mixed-rate mastering."""
import http.cookiejar,json,shutil,tempfile,threading,unittest,urllib.error,urllib.request
from pathlib import Path
from audiosan.core import Store,ident,master_book,read_wave,MODEL
from audiosan.runtime import Runner,Worker
from audiosan.server import App,LocalServer
from test_audiosan import pcm,DummyGPU,FIXTURE

class VoiceoverTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.s=Store(self.root)
        self.p=self.s.create_project('Human narration','# Opening\nWelcome to the audiobook.\n# Conclusion\nThank you for listening.')
        self.a,self.b=[c['segments'][0] for c in self.s.project(self.p)['chapters']]
        self.f=self.root/'recording.wav';pcm(self.f,48000,4); self.data=self.f.read_bytes()
    def tearDown(self): self.tmp.cleanup()
    def save(self,s=None,tid=None,data=None):
        s=s or self.a
        return self.s.save_recording(s['id'],s['text_revision'],tid or ident(),self.data if data is None else data)
    def test_record_replace_and_replay(self):
        first=self.save();second=self.save();self.assertNotEqual(first['id'],second['id']);self.assertEqual(len(self.s.takes(self.a['id'])),2);self.assertEqual(self.s.file_for('takes',first['id']).read_bytes(),self.data)
        s=self.s.project(self.p)['chapters'][0]['segments'][0];self.assertEqual(s['active_take'],second['id']);self.assertEqual(s['metadata']['source'],'human')
        self.assertTrue(self.save(tid=second['id'])['duplicate']);self.assertEqual(len(self.s.takes(self.a['id'])),2)
        self.s.select_take(self.a['id'],first['id']);self.s.approve(self.a['id'],True)
        with self.assertRaises(ValueError): self.save()
        self.s.profile(self.p,{'voice':'Aiden','language':'English','instruction':'new'},MODEL)
        self.assertEqual(self.s.project(self.p)['chapters'][0]['segments'][0]['active_take'],first['id']);self.assertTrue(self.s.project(self.p)['chapters'][0]['segments'][0]['approved'])
        self.assertEqual(self.s.enqueue(self.p),[self.s.jobs(self.p)[0]['id']])
    def test_stale_silent_corrupt_and_queued_upload(self):
        self.s.edit_segment(self.a['id'],'Updated narration.')
        with self.assertRaises(ValueError): self.save()
        a=self.s.project(self.p)['chapters'][0]['segments'][0];self.a=a
        with self.assertRaises(ValueError): self.save(data=b'x'*80)
        pcm(self.f,48000,4,True)
        with self.assertRaises(ValueError): self.save(data=self.f.read_bytes())
        self.s.enqueue(self.p,'segment',a['id'])
        with self.assertRaises(ValueError):self.save()
        self.assertEqual(self.s.takes(a['id']),[])
        self.s.cancel_pending();take=self.save();self.s.edit_segment(a['id'],'Changed again.')
        with self.assertRaises(ValueError):self.s.select_take(a['id'],take['id'])
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
    def test_mixed_rate_book(self):
        human=self.save();self.s.approve(self.a['id'],True);self.s.enqueue(self.p);j=self.s.claim();pcm(self.f,24000,4);ai=self.s.finish(j,self.f);self.s.approve(self.b['id'],True)
        for fmt in ('wav','m4b'):
            eid,r=master_book(self.s,self.p,fmt,True);self.assertEqual(r['chapters'],2);self.assertAlmostEqual(r['seconds'],9.2,delta=.2);self.assertEqual(r['take_ids'],[human['id'],ai]);self.assertTrue(self.s.file_for('exports',eid).exists());self.assertEqual(r['markers_embedded'],2 if fmt=='m4b' else r['markers_embedded'])
        self.assertEqual(read_wave(self.s.file_for('takes',human['id']))['sample_rate'],48000);self.assertEqual(read_wave(self.s.file_for('takes',ai))['sample_rate'],24000)
    def test_binary_endpoint(self):
        runner=Runner(self.s,Worker(self.root/'logs',FIXTURE),DummyGPU());app=App(self.root,runner);server=LocalServer(app);t=threading.Thread(target=server.serve_forever,daemon=True);t.start();base='http://'+server.host
        try:
            opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()));opener.open(server.url).read()
            url=base+'/api/recording?segment='+self.a['id']+'&revision='+self.a['text_revision']+'&take='+ident();headers={'Origin':base,'Content-Type':'audio/wav','X-Audiosan-Request':'1'}
            def upload(o,h): return json.loads(o.open(urllib.request.Request(url,self.data,h)).read())
            with self.assertRaises(urllib.error.HTTPError) as ex:upload(urllib.request.build_opener(),headers)
            self.assertEqual(ex.exception.code,403)
            with self.assertRaises(urllib.error.HTTPError) as ex:upload(opener,headers|{'Origin':'https://example.com'})
            self.assertEqual(ex.exception.code,403)
            result=upload(opener,headers);self.assertEqual(result['info']['source'],'human');self.assertTrue(upload(opener,headers)['duplicate']);self.assertEqual(opener.open(base+'/media/takes/'+result['id']).read(),self.data)
        finally:server.shutdown();server.server_close();runner.close();t.join(2)
if __name__=='__main__':unittest.main()
