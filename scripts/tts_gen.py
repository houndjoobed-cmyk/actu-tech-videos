import json, pathlib, numpy as np, scipy.signal as ss, scipy.io.wavfile as wf
from piper import PiperVoice, SynthesisConfig
from script import SCENES

_SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
_BASE_DIR = pathlib.Path.cwd().parent if pathlib.Path.cwd().name == "scripts" else pathlib.Path.cwd()
_AUDIO_DIR = _BASE_DIR / "audio"
_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
_TTS_CANDIDATES = [
    _BASE_DIR / "tts" / "vits-piper-fr_FR-siwis-medium",
    _SCRIPT_DIR.parent / "tts" / "vits-piper-fr_FR-siwis-medium",
    pathlib.Path(r"C:\Users\HOUNDJO\Downloads\video-tiktok\tts\vits-piper-fr_FR-siwis-medium"),
    pathlib.Path("/home/claude/tts/vits-piper-fr_FR-siwis-medium"),
]
d = str(next((p for p in _TTS_CANDIDATES if p.exists()), _TTS_CANDIDATES[0]))
v=PiperVoice.load(f"{d}/fr_FR-siwis-medium.onnx",config_path=f"{d}/fr_FR-siwis-medium.onnx.json")
syn=SynthesisConfig(length_scale=0.9,noise_scale=0.6,noise_w_scale=0.7)
info={}
for sid,txt,disp in SCENES:
    parts=[]
    for ch in v.synthesize(txt,syn_config=syn):
        parts.append(ch.audio_float_array.astype(np.float32)); sr=ch.sample_rate
        parts.append(np.zeros(int(0.14*sr),dtype=np.float32))
    x=np.concatenate(parts[:-1])
    x=ss.resample_poly(x,44100,sr).astype(np.float32)
    env=np.convolve(np.abs(x),np.ones(441)/441,mode="same")
    idx=np.where(env>0.03*env.max())[0]
    s0,s1=idx[0]/44100,idx[-1]/44100
    x=x/np.abs(x).max()*0.9
    wf.write(str(_AUDIO_DIR / f"{sid}.wav"),44100,(x*32767).astype(np.int16))
    info[sid]={"dur":len(x)/44100,"speech_start":float(s0),"speech_end":float(s1)}
    print(sid,round(len(x)/44100,2),round(s0,2),round(s1,2))
with open(_AUDIO_DIR / "info.json","w",encoding="utf-8") as _f:
    json.dump(info,_f,ensure_ascii=False,indent=2)
print("total",round(sum(v["dur"] for v in info.values()),1))
