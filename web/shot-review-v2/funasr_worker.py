"""Local FunASR process: one model load, JSON responses, no remote fallback."""
import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path


def load(app):
    for source in (app/'FunASR-main', app.parent/'FunASR-main'):
        if source.is_dir():
            sys.path.insert(0,str(source))
            break
    os.environ.update(HF_HUB_OFFLINE='1',MODELSCOPE_OFFLINE='1',HF_HOME=str(app/'FunASR_models'),
                      MODELSCOPE_CACHE=str(app/'FunASR_models'))
    root=app/'FunASR_models/models/iic'
    names=('speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch',
           'speech_fsmn_vad_zh-cn-16k-common-pytorch',
           'punc_ct-transformer_cn-en-common-vocab471067-large')
    models=[root/name for name in names]
    if not all((p/'model.pt').is_file() for p in models):
        raise RuntimeError('协同审阅平台的 FunASR 本地模型文件不完整')
    import torch
    from funasr import AutoModel
    torch.set_num_threads(min(4,os.cpu_count() or 1))
    device='cuda:0' if torch.cuda.is_available() else 'cpu'
    return AutoModel(model=str(models[0]),vad_model=str(models[1]),punc_model=str(models[2]),
                     device=device,disable_update=True)


def transcribe(model,app,p):
    import numpy as np
    ffmpeg=app/'external_files/ffmpeg.exe'
    if not ffmpeg.is_file():
        raise RuntimeError('找不到协同审阅平台附带的音频解码器')
    proc=subprocess.run([str(ffmpeg),'-nostdin','-v','error','-i',str(p),'-vn','-ac','1','-ar','16000',
                         '-t','600','-f','s16le','pipe:1'],capture_output=True,timeout=35,
                        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if proc.returncode or not proc.stdout:
        raise RuntimeError('音频读取失败，请回听原录音或重新导入')
    pcm=np.frombuffer(proc.stdout,dtype='<i2').astype(np.float32)/32768
    if pcm.size>=600*16000:
        raise RuntimeError('单次自动转写最多 10 分钟，请分段导入')
    res=model.generate(input=pcm,fs=16000,batch_size_s=60,disable_pbar=True,sentence_timestamp=True)
    item=(res or [{}])[0]
    text=str(item.get('text') or '').strip()
    if not text:
        raise RuntimeError('没有识别到清晰语音，请回听或手动填写')
    segs=[]
    for s in item.get('sentence_info') or []:
        if t:=str(s.get('text') or '').strip():
            a=max(0,int(s.get('start') or 0)); b=max(a,int(s.get('end') or a))
            segs.append(dict(start_ms=a,end_ms=b,text=t))
    return dict(status='done',engine='FunASR Paraformer',text=text,segments=segs)


if __name__=='__main__':
    app=Path(sys.argv[1])
    out=sys.stdout
    model=None
    for line in sys.stdin:
        try:
            with contextlib.redirect_stdout(sys.stderr):
                if model is None:
                    model=load(app)
                result=transcribe(model,app,Path(json.loads(line)['path']))
        except Exception as e:
            result=dict(status='error',message=str(e))
        out.write(json.dumps(result,ensure_ascii=False)+'\n')
        out.flush()
