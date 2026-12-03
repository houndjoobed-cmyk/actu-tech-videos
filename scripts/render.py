import sys, shutil, subprocess, json, numpy as np, cv2
from engine import *
import scenes as SCN
from scenes import *

def make_bg(base,line):
    fr=np.zeros((FH,FW,3),np.uint8); fr[:]=base
    step=36*S
    fr[::step,:]=line; fr[:,::step]=line
    fr[1::step,:]=line; fr[:,1::step]=line
    return fr
BG_CREAM=make_bg(BG,GRID); BG_RED=make_bg(RED,(208,48,30))
CHIP=None
def frame_at(gt):
    global CHIP
    sc=None
    for s in SC:
        if s['start']<=gt<s['start']+s['D']: sc=s;break
    if sc is None: sc=SC[-1]
    t=gt-sc['start']; sid=sc['id']
    fr=(BG_RED if sid=="s12" else BG_CREAM).copy()
    c=Ctx(fr,t,sc['D'],sid)
    SCENE_FN[sid](c,SCENE_T[sid])
    caption(c,sid)
    if sid!="s12":
        if CHIP is None:
            CHIP=text_sprite("DIGITAL SOLUTIONS",17,800,(128,118,100))
        place(fr,CHIP,112,58,1,0,0.9)
    return cv2.resize(fr,(W,H),interpolation=cv2.INTER_AREA)

if __name__=="__main__":
    mode=sys.argv[1]
    if mode=="stills":
        frac=float(sys.argv[2]); idx=[int(x) for x in sys.argv[3].split(",")]
        ims=[]
        for i in idx:
            s=SC[i]; gt=s['start']+min(s['D']-0.3,s['D']*frac); ims.append(cv2.resize(frame_at(gt),(360,640),interpolation=cv2.INTER_AREA))
        row=np.hstack(ims); cv2.imwrite(sys.argv[4],row[:,:,::-1])
    elif mode=="full":
        n=int(TOTAL*FPS); out=sys.argv[2]
        ffmpeg_bin=shutil.which("ffmpeg") or r"C:\Users\HOUNDJO\.gemini\antigravity\bin\ffmpeg.exe"
        p=subprocess.Popen([ffmpeg_bin,"-y","-v","error","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}","-r",str(FPS),"-i","-",
            "-c:v","libx264","-preset","veryfast","-crf","17","-pix_fmt","yuv420p","-movflags","+faststart",out],stdin=subprocess.PIPE)
        import time; t0=time.time()
        for k in range(n):
            p.stdin.write(frame_at(k/FPS).tobytes())
            if k%60==0: print(k,n,round(time.time()-t0),flush=True)
        p.stdin.close(); p.wait(); print("done",flush=True)
