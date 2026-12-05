"""TEST ONLY: deterministic PCM fixture, never reachable by the production launcher."""
import array,json,math,sys,time,wave
for line in sys.stdin:
    r=json.loads(line); rid=r['id']
    if r['op']=='probe': result={'python':sys.executable,'torch':'fixture','qwen':'fixture','cuda':False,'gpu':'TEST FIXTURE - no AI','vram_gib':None,'model_path':'fixture','bf16':False}
    elif r['op']=='render':
        if r['text'].startswith('FAIL'): print(json.dumps({'id':rid,'ok':False,'error':'Controlled failure'}),flush=True); continue
        time.sleep(.08); rate=24000; n=rate*4; vals=array.array('h',(round(5500*math.sin(2*math.pi*200*i/rate)*(.4+.6*abs(math.sin(i/rate*2)))) for i in range(n)))
        if sys.byteorder=='big': vals.byteswap()
        with wave.open(r['output'],'wb') as w:w.setparams((1,2,rate,0,'NONE','not compressed'));w.writeframes(vals.tobytes())
        result={'seconds':4,'inference_seconds':.08,'sample_rate':rate,'model_path':'TEST FIXTURE'}
    else: break
    print(json.dumps({'id':rid,'ok':True,'result':result}),flush=True)
