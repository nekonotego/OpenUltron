"""Can people call "ホシミ"? Synthetic voices call it; real Japanese speech (FLEURS) must not."""
import asyncio, itertools, random, subprocess, sys, tarfile, urllib.request, io
from pathlib import Path
import numpy as np, soundfile as sf, edge_tts, sherpa_onnx
SR=16000; W=Path("w"); W.mkdir(exist_ok=True); random.seed(1)
def get(u,to):
    urllib.request.urlretrieve(u,to); return to
R="https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/"
M={"en":"sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01","zh":"sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"}
for m in M.values():
    tarfile.open(get(R+m+".tar.bz2",W/"m.tar.bz2")).extractall(W,filter="data")
JA=["ja-JP-NanamiNeural","ja-JP-KeitaNeural"]
async def voices():
    v=await edge_tts.list_voices()
    return JA+sorted(x["ShortName"] for x in v if "Multilingual" in x["ShortName"])
V=asyncio.run(voices()); print("voices",len(V),V)
CALLS=["ホシミ。","ねえ、ホシミ。","ホシミ、今何時？","ホシミ、今日の天気を教えて。"]
async def say(text,voice,rate,out):
    for _ in range(3):
        try:
            await edge_tts.Communicate(text,voice,rate=rate).save(str(out)+".mp3"); break
        except Exception as e: err=e; await asyncio.sleep(2)
    else: print("tts",voice,err); return None
    subprocess.run(["ffmpeg","-y","-loglevel","error","-i",str(out)+".mp3","-ar",str(SR),"-ac","1",str(out)],check=True)
    return sf.read(out,dtype="float32")[0]
async def make():
    out=[]
    for i,(v,t,r) in enumerate(itertools.product(V,CALLS,["-10%","+0%","+20%"])):
        if v not in JA and r!="+0%": continue
        a=await say(t,v,r,W/f"p{i}.wav")
        if a is not None: out.append((v,t,a))
    return out
P=asyncio.run(make()); print("calls",len(P))
def room(a,snr=20):
    n=np.random.default_rng(len(a)).normal(0,1,len(a)+SR); x=np.concatenate([np.zeros(SR//2),a*.3/max(abs(a).max(),1e-3),np.zeros(SR//2)])
    n*=np.sqrt(np.mean(x**2))/10**(snr/20); return (x+n[:len(x)]).astype(np.float32)
P=[(v,t,room(a)) for v,t,a in P]
neg=[]
f=get("https://huggingface.co/datasets/google/fleurs/resolve/main/data/ja_jp/audio/test.tar.gz",W/"n.tgz")
for m in tarfile.open(f):
    if m.isfile() and m.name.endswith(".wav"): 
        a,s=sf.read(io.BytesIO(tarfile.open(f).extractfile(m).read()),dtype="float32") if False else (None,None)
tar=tarfile.open(f)
for m in tar.getmembers():
    if m.isfile() and m.name.endswith(".wav"):
        a,s=sf.read(io.BytesIO(tar.extractfile(m).read()),dtype="float32"); assert s==SR
        neg.append(a*.3/max(abs(a).max(),1e-3))
hours=sum(map(len,neg))/SR/3600; print(f"real speech {len(neg)} clips {hours:.2f} h")
NEAR=["新しいパソコンが欲しいです。","それ、欲しい。見せて。","今夜は星を見に行こう。","星見公園はどこですか。","楽しみにしています。","惜しみなく使ってください。","干し芋が好きです。","足し算と引き算。","細見さんに電話して。","もしもし、聞こえますか。","ほしみたいに光る。","押し込みすぎないで。"]
async def near():
    return [(t,room(await say(t,v,"+0%",W/"x.wav"))) for t in NEAR for v in JA]
N2=asyncio.run(near())
def spot(code,lines,score,thr):
    d=W/M[code]; k=W/"k.txt"; k.write_text("\n".join(lines)+"\n",encoding="utf-8")
    g=lambda p:str(sorted(d.glob(p+"-epoch-12-*.int8.onnx"))[0])
    return sherpa_onnx.KeywordSpotter(tokens=str(d/"tokens.txt"),encoder=g("encoder"),decoder=g("decoder"),joiner=g("joiner"),keywords_file=str(k),num_threads=4,keywords_score=score,keywords_threshold=thr,num_trailing_blanks=1)
def hits(sp,a):
    s=sp.create_stream(); s.accept_waveform(SR,a); s.accept_waveform(SR,np.zeros(SR//2,np.float32)); s.input_finished(); n=0
    while sp.is_ready(s):
        sp.decode_stream(s)
        if sp.get_result(s): n+=1; sp.reset_stream(s)
    return n
toks={l.split()[0] for l in (W/M["zh"]/"tokens.txt").read_text(encoding="utf-8").splitlines()}
zh=[]
for h,x,m in itertools.product(["h ōu","h ǒu","h òu","h uò","h uǒ"],["x ī","x ǐ","x í","sh ī","x ì"],["m ī","m ǐ","m ì","m í"]):
    k=f"{h} {x} {m}"
    if all(t in toks for t in k.split()): zh.append(k)
en=[t for t in sherpa_onnx.text2token(["HOSHIMI","HO SHI MI","HOSHI MI","HO SHE ME","HOSHE ME","HOE SHE ME","HO SHEE MEE"],tokens=str(W/M["en"]/"tokens.txt"),tokens_type="bpe",bpe_model=str(W/M["en"]/"bpe.model"))]
en=[" ".join(t) for t in en]; print("en",en); print("zh",len(zh))
def test(code,lines,score,thr,full=True):
    sp=spot(code,[f"{l} @K{i}" for i,l in enumerate(lines)],score,thr)
    ja=[hits(sp,a)>0 for v,t,a in P if v in JA]; ot=[hits(sp,a)>0 for v,t,a in P if v not in JA]
    r=f"ja {np.mean(ja):.0%} other {np.mean(ot):.0%}"
    if full:
        nb=sum(hits(sp,a)>0 for _,a in N2); fa=sum(hits(sp,a) for a in neg); r+=f" | near-words {nb}/{len(N2)} | false {fa} = {fa/hours:.1f}/h"
    return np.mean(ja),r
for code,ls in (("en",en),("zh",zh)):
    one=[(test(code,[l],2.0,.1,False),l) for l in ls]; one.sort(key=lambda x:-x[0][0])
    for (m,r),l in one[:8]: print(code,"single",l,r)
    best=[l for _,l in one]
    for k in (3,8,20):
        for score,thr in ((1.5,.25),(2,.15),(2.5,.1),(3,.05)):
            print(code,"top",k,score,thr,test(code,best[:k],score,thr)[1],flush=True)
from faster_whisper import WhisperModel
for name in ("tiny","small"):
    w=WhisperModel(name,device="cpu",compute_type="int8"); from collections import Counter; c=Counter()
    for v,t,a in P:
        for hw in (None,"ホシミ"):
            seg,_=w.transcribe(a,language="ja",beam_size=1,hotwords=hw,without_timestamps=True); c[(hw,t,"".join(s.text for s in seg)[:14])]+=1
    print("whisper",name)
    for k,n in c.most_common(70): print("  ",n,k)
