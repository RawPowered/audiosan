"""Public first-run and saved-narration source regression tests."""
import hashlib, json, shutil, tempfile, unittest
from pathlib import Path
from audiosan import __version__
from audiosan.core import Store, ident, fingerprint, settings_default, export_selection, master_book, now
from test_audiosan import pcm

class PublicReleaseTests(unittest.TestCase):
    def test_clean_first_run(self):
        with tempfile.TemporaryDirectory() as td:
            s=Store(Path(td)); self.assertEqual(s.list_projects(),[])
            self.assertEqual(s.settings()['instruction'],''); self.assertEqual(s.settings()['profile'],'')
            root=Path(__file__).resolve().parents[1]
            ui=(root/'audiosan/web/app.js').read_text(encoding='utf-8')
            self.assertIn("const sampleText='';",ui)
            self.assertIn("const UI_VERSION='"+__version__+"';",ui)
            self.assertIn(__version__,(root/'audiosan/web/index.html').read_text(encoding='utf-8'))
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
    def test_human_history_export_and_queue_guard(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); s=Store(root); pid=s.create_project('Test book','# Opening\nFirst passage.\n# Chapter 1\nSecond passage.\n# Chapter 2\nUnrecorded passage.')
            p=s.project(pid); a,b,c=[ch['segments'][0] for ch in p['chapters']]
            f=root/'input.wav'; pcm(f,48000,2); raw=f.read_bytes()
            human=[s.save_recording(x['id'],x['text_revision'],ident(),raw)['id'] for x in (a,b)]
            # Reproduce a legacy project whose selected take was changed to AI.
            aid=ident(); path=Path('projects')/pid/'audio'/(aid+'.wav'); pcm(root/path,24000,2)
            with s.conn() as db:
                db.execute('INSERT INTO takes VALUES(?,?,?,?,?,?,?)',(aid,a['id'],fingerprint(a['spoken'],p['profile']|{'model':p['model']}),str(path),2.,json.dumps({'source':'ai'}),now()))
                db.execute('UPDATE segments SET active_take=? WHERE id=?',(aid,a['id']))
            p=s.project(pid); self.assertEqual(p['chapters'][0]['segments'][0]['active_take'],aid)
            _,report=export_selection(p,'human','through',p['chapters'][1]['id'])
            self.assertEqual(report['take_ids'],human); self.assertEqual(report['recovered_human_takes'],1); self.assertEqual(report['ai_passages'],0)
            with self.assertRaises(ValueError): export_selection(p,'human','book')
            _,partial=export_selection(p,'human','book',allow_partial=True); self.assertTrue(partial['partial']); self.assertEqual(partial['included_passages'],2)
            self.assertEqual(s.enqueue(pid,'segment',a['id'],True),[])
            self.assertEqual(s.enqueue(pid,'segment',b['id'],True),[])
            before=[hashlib.sha256(s.file_for('takes',x).read_bytes()).hexdigest() for x in human]
            eid,result=master_book(s,pid,'m4b',source='human',scope='through',selected=p['chapters'][1]['id'])
            self.assertEqual(result['take_ids'],human); self.assertEqual(result['ai_passages'],0); self.assertEqual(result['markers_embedded'],2)
            self.assertTrue(s.file_for('exports',eid).is_file()); self.assertEqual(s.jobs(pid),[])
            self.assertEqual(s.project(pid)['chapters'][0]['segments'][0]['active_take'],aid)
            self.assertEqual(before,[hashlib.sha256(s.file_for('takes',x).read_bytes()).hexdigest() for x in human])
if __name__=='__main__': unittest.main()
