"""Can people call "ホシミ"? Synthetic voices call it; real Japanese speech (FLEURS) must not."""
import asyncio, itertools, random, subprocess, sys, tarfile, urllib.request, io
from pathlib import Path
import numpy as np, soundfile as sf, edge_tts, sherpa_onnx
SR=16000; W=Path("w"); W.mkdir(exist_ok=True); random.seed(1)
def get(u,to):
    urllib.request.urlretrieve(u,to); return to
R="https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/"
M={"mix":"sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20","zh":"sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"}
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
    g=lambda p:str((sorted(d.glob(p+"-epoch-12-*.int8.onnx")) or sorted(d.glob(p+"*int8.onnx")) or sorted(d.glob(p+"*.onnx")))[0])
    return sherpa_onnx.KeywordSpotter(tokens=str(d/"tokens.txt"),encoder=g("encoder"),decoder=g("decoder"),joiner=g("joiner"),keywords_file=str(k),num_threads=4,keywords_score=score,keywords_threshold=thr,num_trailing_blanks=1)
def hits(sp,a):
    s=sp.create_stream(); s.accept_waveform(SR,a); s.accept_waveform(SR,np.zeros(SR//2,np.float32)); s.input_finished(); n=0
    while sp.is_ready(s):
        sp.decode_stream(s)
        if sp.get_result(s): n+=1; sp.reset_stream(s)
    return n

random.shuffle(neg)
import time
MODE=sys.argv[1]
print([ (p.name,p.stat().st_size) for m in M.values() for p in (W/m).glob("*")]) if MODE=="mix" else None
def grid(code,cands,files=None):
    toks={l.split()[0] for l in (W/M[code]/"tokens.txt").read_text(encoding="utf-8").splitlines() if l.strip()}
    c=[k for k in cands if all(t in toks for t in k.split())]
    print(code,"usable",len(c),"of",len(cands), sorted(toks)[:400] if len(c)<3 else "")
    t0=time.time(); sc=[]
    for k in c:
        sp=spot(code,[k+" @K"],2.0,.1)
        ja=np.mean([hits(sp,a)>0 for v,t,a in P if v in JA]); ot=np.mean([hits(sp,a)>0 for v,t,a in P if v not in JA]); sc.append((ja+ot/2,ja,ot,k))
    sc.sort(reverse=True); print("scan s",round(time.time()-t0))
    for x in sc[:12]: print("  single",x)
    best=[x[3] for x in sc]
    sub=neg[:120]; hs=sum(map(len,sub))/SR/3600
    for n in (1,4,12):
        for score,thr in ((1.5,.25),(2,.15),(2.5,.1),(3,.05)):
            sp=spot(code,[f"{l} @K{i}" for i,l in enumerate(best[:n])],score,thr)
            ja=np.mean([hits(sp,a)>0 for v,t,a in P if v in JA]); ot=np.mean([hits(sp,a)>0 for v,t,a in P if v not in JA])
            nb=[t for t,a in N2 if hits(sp,a)]; fa=sum(hits(sp,a) for a in sub)
            print(f"{code} top{n} {score}/{thr} ja {ja:.0%} other {ot:.0%} near {len(nb)}/24 {sorted(set(nb))} false {fa/hs:.1f}/h ({hs:.2f}h)",flush=True)
if MODE=="zh":
    grid("zh",[f"{h} {x} {m}" for h,x,m in itertools.product(["h ōu","h ǒu","h òu","h uò","h uǒ","h uǒ"],["x ī","x ǐ","x í","sh ī","x ì"],["m ī","m ǐ","m ì","m í"])])
elif MODE=="mix":
    grid("mix",[f"HH {o} {sh} {i} M {j}" for o,sh,i,j in itertools.product(["OW1","OW0","AO1","AO0","AA1"],["SH"],["IY1","IY0","IH1","IH0"],["IY1","IY0","IH0"])]
      +[f"{h} {x} {m}" for h,x,m in itertools.product(["h ōu","h ǒu","h uǒ"],["x ī","x ǐ"],["m ī","m ǐ","m ì"])])
else:
    from faster_whisper import WhisperModel; from collections import Counter
    for name in ("tiny","small"):
        w=WhisperModel(name,device="cpu",compute_type="int8")
        for hw in (None,"ホシミ"):
            c=Counter(); f=lambda a:"".join(s.text for s in w.transcribe(a,language="ja",beam_size=1,hotwords=hw,without_timestamps=True)[0]).strip()
            for v,t,a in P: c[("JA" if v in JA else "other",f(a)[:16])]+=1
            print("== whisper",name,hw)
            for k,n in sorted(c.items(),key=lambda x:(x[0][0],-x[1])): print("  ",n,*k)
            print("  near",[f(a)[:14] for t,a in N2][::2],flush=True)
