"""Run with the user's existing Qwen Python executable. Newline JSON is the sole stdout protocol."""
import contextlib, importlib.metadata, json, os, sys, time, traceback
from pathlib import Path
os.environ['HF_HUB_OFFLINE']='1'
os.environ['TRANSFORMERS_OFFLINE']='1'
os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
os.environ['DO_NOT_TRACK']='1'
PROTOCOL=sys.stdout
sys.stdout=sys.stderr

def send(obj):
    PROTOCOL.write(json.dumps(obj,ensure_ascii=False)+'\n'); PROTOCOL.flush()

def local_model(model):
    path=Path(model).expanduser()
    if path.is_dir(): resolved=path.resolve()
    else:
        if model not in ('Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice','Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice'):
            raise ValueError('Choose a supported CustomVoice model ID or a local model directory.')
        from huggingface_hub import snapshot_download
        try: resolved=Path(snapshot_download(model,local_files_only=True))
        except Exception as exc: raise RuntimeError('Model not found in the local Hugging Face cache. Use your existing Qwen demo to download it first, or choose the local checkpoint directory.') from exc
    if not (resolved/'config.json').is_file(): raise ValueError('Local checkpoint is missing config.json.')
    return str(resolved)

def probe(model,device):
    import torch
    from qwen_tts import Qwen3TTSModel
    import soundfile
    cuda=torch.cuda.is_available()
    if device=='cuda:0' and not cuda: raise RuntimeError('CUDA is unavailable in this Python environment. Select the Python executable from your working Qwen virtual environment.')
    path=local_model(model)
    return {'python':sys.executable,'torch':torch.__version__,'qwen':importlib.metadata.version('qwen-tts'),'cuda':cuda,'gpu':torch.cuda.get_device_name(0) if cuda else 'CPU','vram_gib':round(torch.cuda.get_device_properties(0).total_memory/1024**3,2) if cuda else None,'model_path':path,'bf16':bool(torch.cuda.is_bf16_supported()) if cuda else False}

def serve():
    model=None; loaded=None; torch=None
    for line in sys.stdin:
        rid=None
        try:
            req=json.loads(line); rid=req['id']; op=req['op']
            if op=='probe': send({'id':rid,'ok':True,'result':probe(req['model'],req['device'])}); continue
            if op=='stop': return
            if op!='render': raise ValueError('Unsupported worker operation.')
            import torch
            import numpy as np
            import soundfile as sf
            from qwen_tts import Qwen3TTSModel
            key=(req['model'],req['device'])
            if key!=loaded:
                model=None; loaded=None
                if torch.cuda.is_available(): torch.cuda.empty_cache()
                if key[1]=='cuda:0' and not torch.cuda.is_available(): raise RuntimeError('CUDA unavailable. Check setup.')
                dtype=torch.bfloat16 if key[1]=='cuda:0' and torch.cuda.is_bf16_supported() else torch.float16 if key[1]=='cuda:0' else torch.float32
                model=Qwen3TTSModel.from_pretrained(local_model(key[0]),device_map=key[1],dtype=dtype,attn_implementation='sdpa',local_files_only=True)
                loaded=key
            if not isinstance(req['text'],str) or not req['text'].strip(): raise ValueError('Empty spoken passage.')
            start=time.monotonic()
            wavs,sr=model.generate_custom_voice(text=req['text'],language=req['language'],speaker=req['voice'],instruct=req['instruction'])
            a=np.asarray(wavs[0],dtype=np.float32).reshape(-1)
            if len(a)<sr//5 or len(a)>sr*600 or not np.isfinite(a).all(): raise RuntimeError('Model returned invalid audio.')
            peak=float(np.max(np.abs(a)))
            if peak<0.003: raise RuntimeError('Model returned near-silent audio.')
            if peak>1.0: a=a*(0.98/peak)
            sf.write(req['output'],a,int(sr),format='WAV',subtype='PCM_16')
            send({'id':rid,'ok':True,'result':{'seconds':len(a)/sr,'inference_seconds':time.monotonic()-start,'sample_rate':int(sr),'input_peak':peak,'model_path':local_model(key[0])}})
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            send({'id':rid,'ok':False,'error':str(exc)[:1000]})
            if torch is not None and torch.cuda.is_available():
                with contextlib.suppress(Exception): torch.cuda.empty_cache()
if __name__=='__main__': serve()
