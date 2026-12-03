import pathlib, numpy as np, scipy.io.wavfile as wf, scipy.signal as ss, json
import scenes as SCN
_BASE_DIR = pathlib.Path.cwd().parent if pathlib.Path.cwd().name == "scripts" else pathlib.Path.cwd()
if not (_BASE_DIR / "audio").exists():
    _BASE_DIR = pathlib.Path(__file__).resolve().parent.parent
_AUDIO_DIR = _BASE_DIR / "audio"
SR=44100; rng=np.random.default_rng(7)
def tarr(d): return np.arange(int(d*SR))/SR
def sine_sweep(f0,f1,d,decay):
    t=tarr(d); f=f0*(f1/f0)**(t/d); return np.sin(2*np.pi*np.cumsum(f)/SR)*np.exp(-t*decay)
def tone(f,d,decay,harm=((1,1.0),(2.76,0.35),(5.4,0.12))):
    t=tarr(d); return sum(a*np.sin(2*np.pi*f*h*t) for h,a in harm)*np.exp(-t*decay)
def noise(d): return rng.standard_normal(int(d*SR))
def lp(x,fc): b,a=ss.butter(2,fc/(SR/2),'low'); return ss.lfilter(b,a,x)
def hp(x,fc): b,a=ss.butter(2,fc/(SR/2),'high'); return ss.lfilter(b,a,x)
def bp(x,f0,f1): b,a=ss.butter(2,[f0/(SR/2),f1/(SR/2)],'band'); return ss.lfilter(b,a,x)
def swept_noise(d,f0,f1,amp_shape):
    n=noise(d); out=np.zeros_like(n); y=0.0; z=0.0
    fc=np.geomspace(f0,f1,len(n))
    a=1-np.exp(-2*np.pi*fc/SR)
    for i in range(len(n)):
        y+=a[i]*(n[i]-y); z+=a[i]*(y-z); out[i]=y-z
    out=out/np.abs(out).max(); t=np.linspace(0,1,len(n)); return out*amp_shape(t)
def norm(x,peak=0.8): return x/(np.abs(x).max()+1e-9)*peak
def pad(x,d): 
    n=int(d*SR); return np.pad(x,(0,max(0,n-len(x))))[:n] if n>len(x) else x

def S_pop(): return norm(sine_sweep(380,900,0.11,28)+0.3*hp(noise(0.11),3000)*np.exp(-tarr(0.11)*80))
def S_pop_lo(): return norm(sine_sweep(170,430,0.16,20)+0.2*lp(noise(0.16),900)*np.exp(-tarr(0.16)*40))
def S_tick(): 
    t=tarr(0.07); return norm(hp(noise(0.07),2500)*np.exp(-t*90)*0.8+np.sin(2*np.pi*1900*t)*np.exp(-t*70)*0.6)
def S_whoosh(d=0.42): return norm(swept_noise(d,350,3800,lambda t:np.sin(np.pi*t)**1.5))*0.9
def S_swipe(): return norm(swept_noise(0.22,500,3500,lambda t:np.sin(np.pi*t)))*0.8
def S_ding():
    a=tone(1318,0.9,5.5); b=tone(1976,0.6,7,((1,1),)); a[:len(b)]+=0.5*b; return norm(a)
def S_chime():
    out=np.zeros(int(1.3*SR))
    for i,f in enumerate((1047,1319,1568,2093)):
        s=tone(f,0.8,5,((1,1),(2.0,0.25),(3.0,0.1))); o=int(i*0.075*SR); out[o:o+len(s)]+=s[:len(out)-o]
    return norm(out)
def S_coin():
    out=np.zeros(int(0.9*SR)); a=tone(988,0.12,18,((1,1),(2,.4),(3,.2))); b=tone(1319,0.6,6,((1,1),(2,.4),(3,.2)))
    out[:len(a)]+=a; o=int(0.085*SR); out[o:o+len(b)]+=b; return norm(out)
def S_impact():
    t=tarr(0.7); return norm(sine_sweep(95,38,0.7,5)+0.35*lp(noise(0.7),400)*np.exp(-t*9)+0.12*hp(noise(0.7),4000)*np.exp(-t*25),0.95)
def S_stamp():
    t=tarr(0.35); return norm(sine_sweep(210,60,0.35,12)+0.5*lp(noise(0.35),1500)*np.exp(-t*30)+0.2*hp(noise(.35),3500)*np.exp(-t*60),0.9)
def S_riser(d=1.3):
    r=swept_noise(d,250,6000,lambda t:t**1.6); s=sine_sweep(220,1400,d,-0.0)*np.linspace(0,1,int(d*SR))**2*0.35
    x=r+s*0.6; fade=np.ones(len(x)); fade[-int(0.04*SR):]=np.linspace(1,0,int(0.04*SR)); return norm(x*fade,0.7)
def S_fail():
    out=np.zeros(int(0.7*SR))
    for i,f in enumerate((311,261,208)):
        t=tarr(0.22); w=ss.sawtooth(2*np.pi*f*t)*np.exp(-t*7); w=lp(w,1400); o=int(i*0.17*SR); out[o:o+len(w)]+=w[:len(out)-o]
    return norm(out,0.8)
def S_sparkle():
    out=np.zeros(int(0.9*SR))
    for i in range(6):
        f=rng.choice([2093,2637,3136,3520,4186]); s=tone(f,0.25,14,((1,1),(2,0.3))); o=int(i*0.09*SR+rng.random()*0.02*SR); out[o:o+len(s)]+=s[:len(out)-o]*0.5
    return norm(out,0.6)
SFX={"pop":S_pop,"pop_lo":S_pop_lo,"tick":S_tick,"whoosh":S_whoosh,"swipe":S_swipe,"ding":S_ding,"chime":S_chime,"coin":S_coin,
     "impact":S_impact,"stamp":S_stamp,"riser":S_riser,"fail":S_fail,"sparkle":S_sparkle}
CACHE={}
def sfx(name):
    if name not in CACHE: CACHE[name]=SFX[name]()
    return CACHE[name]

total=SCN.TOTAL+1.0
N=int(total*SR)
voice=np.zeros(N); fx=np.zeros(N); music=np.zeros(N)
# voix
for s in SCN.SC:
    sr_,x=wf.read(str(_AUDIO_DIR / f"{s['id']}.wav")); x=x.astype(np.float32)/32767
    o=int((s['start']+s['vt'])*SR); voice[o:o+len(x)]+=x[:N-o]
# bruitages
cnt=0
for s in SCN.SC:
    for (t,name,g) in SCN.SCENE_E[s['id']]:
        x=sfx(name)*g; o=int((s['start']+t)*SR)
        if o<0 or o>=N: continue
        fx[o:o+len(x)]+=x[:N-o]; cnt+=1
print("events",cnt)
# musique : 100 bpm, Am F C G
bpm=100; beat=60/bpm
def note_f(m): return 440*2**((m-69)/12)
prog=[(57,[57,60,64]),(53,[53,57,60]),(48,[48,52,55]),(55,[55,59,62])]
def kick(): return sine_sweep(130,48,0.2,14)*0.9
def hat(): return hp(noise(0.05),7000)*np.exp(-tarr(0.05)*80)*0.25
def clap(): return bp(noise(0.12),1200,4500)*np.exp(-tarr(0.12)*35)*0.4
nbeats=int(total/beat)+8
for b in range(nbeats):
    o=int(b*beat*SR); bar=b//4; chord=prog[(bar//2)%4]; pos=b%4
    if o>=N: break
    def put(x,gain=1.0,off=0):
        oo=o+int(off*SR)
        if oo<N: music[oo:oo+len(x)]+=x[:N-oo]*gain
    if pos in (0,2): put(kick(),0.8)
    if pos in (1,3): put(clap(),0.5)
    put(hat(),0.8,0); put(hat(),0.5,beat/2)
    # basse
    t=tarr(beat*0.9); fb=note_f(chord[0]-12); put(np.sin(2*np.pi*fb*t)*np.exp(-t*2.5)*0.55,1.0)
    # arpège pincé
    for k,off in enumerate((0,beat/2)):
        m=chord[1][(b*2+k)%3]+12; t2=tarr(0.3); put((ss.sawtooth(2*np.pi*note_f(m)*t2)*0.5)*np.exp(-t2*9)*0.18,1.0,off)
    # nappe
    if pos==0 and bar%2==0:
        d=beat*8; t3=tarr(d); env=np.minimum(t3/0.8,1)*np.minimum((d-t3)/1.0,1)
        pad_=sum(np.sin(2*np.pi*note_f(m)*t3)+0.3*np.sin(4*np.pi*note_f(m)*t3) for m in chord[1])/3
        put(pad_*env*0.28,1.0)
music=lp(music,9000)
# sidechain voix -> musique
env=np.abs(voice); env=np.convolve(env,np.ones(int(0.12*SR))/int(0.12*SR),mode='same'); env=np.minimum(env/0.15,1)
duck=1-0.55*env; music=music*duck
fade=np.ones(N); fade[:int(1.0*SR)]=np.linspace(0,1,int(1.0*SR)); fade[-int(2.0*SR):]=np.linspace(1,0,int(2.0*SR)); music*=fade
mix=voice*1.0+fx*0.42+music*0.16
# compression douce
mix=np.tanh(mix*1.25)/np.tanh(1.25)
mix=mix/np.abs(mix).max()*0.93
st=np.stack([mix,mix],1)
wf.write(str(_BASE_DIR / "mix.wav"),SR,(st*32767).astype(np.int16))
print("mix ok",round(total,1),"peak",float(np.abs(mix).max()), "rms",float(np.sqrt((mix**2).mean())))
