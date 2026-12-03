import json, math, pathlib, re, random, numpy as np, cv2
from engine import *
from script import SCENES

_BASE_DIR = pathlib.Path.cwd().parent if pathlib.Path.cwd().name == "scripts" else pathlib.Path.cwd()
_INFO_CANDIDATES = [
    _BASE_DIR / "audio" / "info.json",
    pathlib.Path(__file__).resolve().parent.parent / "audio" / "info.json",
    pathlib.Path("/home/claude/vid/audio/info.json"),
]
_INFO_PATH = next((p for p in _INFO_CANDIDATES if p.exists()), _INFO_CANDIDATES[0])
with open(_INFO_PATH, encoding="utf-8") as _f:
    INFO=json.load(_f)
PAD_IN,PAD_OUT=0.35,0.35
SC=[];_t=0.0
for sid,tts,disp in SCENES:
    D=INFO[sid]['dur']+PAD_IN+PAD_OUT
    SC.append(dict(id=sid,start=_t,D=D,tts=tts,disp=disp,vt=PAD_IN)); _t+=D
TOTAL=_t
BYID={s['id']:s for s in SC}

# ---------- synchro mots / voix ----------
SPOKEN={"4":6,"3":5,"1":2,"1re":8,"95\u00a0%":26,"70,9\u00a0%":35,"65,2\u00a0%":36,"61,5\u00a0%":36,
        "39\u00a0%":21,"12,8\u00a0%":27,"5.5":15,"GPT-6.2":22,"3\u00a0$":13,"15\u00a0$":14,"0,15\u00a0$":15,"IA":3}
def _norm(w): return w.strip(".,:;!?…")
def words(sid):
    s=BYID[sid]; disp=re.sub(r"(\d) (%|\$|000)",lambda m:m.group(1)+"\u00a0"+m.group(2),s['disp']).replace(" :","\u00a0:")
    ws=disp.split(" "); wt=[]
    for w in ws:
        n=SPOKEN.get(_norm(w),len(_norm(w)))
        if w.endswith((",")): n+=3
        if w.endswith((".",":","!","?","…")): n+=6
        wt.append(max(n,1))
    tot=sum(wt); i0=INFO[sid]['speech_start']; i1=INFO[sid]['speech_end']
    out=[];c=0
    for w,n in zip(ws,wt):
        a=s['vt']+i0+(c/tot)*(i1-i0); b=s['vt']+i0+((c+n)/tot)*(i1-i0); out.append((w,a,b)); c+=n
    return out
_W={s['id']:words(s['id']) for s in SC}
def cue(sid,key,k=0):
    hits=[w for w in _W[sid] if key.lower() in w[0].lower()]
    return hits[min(k,len(hits)-1)][1]
def chunks(sid):
    ws=_W[sid]; out=[];cur=[]
    for w in ws:
        cur.append(w)
        txt=" ".join(x[0] for x in cur)
        if len(cur)>=3 or len(txt)>=22 or w[0].endswith((",",".",":","!","?","…")):
            out.append((txt,cur[0][1])); cur=[]
    if cur: out.append((" ".join(x[0] for x in cur),cur[0][1]))
    return out
CH={s['id']:chunks(s['id']) for s in SC}

# ---------- contexte de dessin ----------
SPC={}
def SP(key,builder):
    if key not in SPC: SPC[key]=builder()
    return SPC[key]

class Ctx:
    def __init__(s,fr,t,D,sid): s.fr,s.t,s.D,s.sid=fr,t,D,sid; s.ex=clamp((D-t)/0.25)
    def show(s,sp,cx,cy,t0,dur=0.42,scale=1.0,rot=0.0,mode="pop",alpha=1.0,bob=0.0):
        u=(s.t-t0)/dur
        if u<=0: return
        if mode=="pop": sc=ease_out_back(u)*scale
        elif mode=="elastic": sc=ease_out_elastic(u)*scale
        else:
            sc=scale; cy=cy+(1-ease_out_cubic(u))*70
        sc*=0.94+0.06*s.ex
        if bob: cy+=math.sin((s.t-t0)*3.2)*bob
        place(s.fr,sp,cx,cy,sc,rot,clamp(u*4)*s.ex*alpha)
    def local(s,t0,dur): return clamp((s.t-t0)/dur)

def kicker(c,text,t0=0.3):
    c.show(SP("k_"+text,lambda:text_sprite(text,30,800,INK)),360,150,t0,0.35,mode="slide")
def fit_line(parts,size,maxw=640):
    while True:
        f=font(size,900); w=sum(f.getlength(t) for t,_ in parts)/S
        if w<=maxw or size<30: return size
        size-=2
def title(c,lines,t0=0.45,y0=235,size=80,gap=88):
    for i,parts in enumerate(lines):
        key="t_"+"|".join(t for t,_ in parts)+str(size)
        sz=fit_line(parts,size)
        sp=SP(key,lambda p=parts,z=sz:multi_text(p,z,900))
        c.show(sp,360,y0+i*gap,t0+0.2*i,0.45)

def caption(c,sid):
    if sid=="s12": return
    ch=CH[sid]; idx=-1
    for i,(txt,t0) in enumerate(ch):
        if c.t>=t0-0.04: idx=i
    if idx<0: return
    txt,t0=ch[idx]
    def build():
        f=font(40,800); w=f.getlength(txt)/S+56
        def fn(d,img,x,y,ww,hh): dtext(d,x+ww/2,y+hh/2+1,txt,40,800,INK)
        return card(w,84,fill=WHITE,r=22,sh=7,ow=4,fn=fn)
    sp=SP("cap_"+txt,build)
    u=(c.t-t0)/0.14
    sc=0.88+0.12*ease_out_back(u,1.2)
    place(c.fr,sp,360,962,sc*(0.96+0.04*c.ex),0,c.ex*clamp(u*5+0.3))

# ---------- effets ----------
PAL=[RED,ORANGE,YELLOW,BLUE,GREEN,WHITE]
def confetti(c,t0,cx,cy,n=70,seed=1,spread=(-160,-20),speed=(350,900)):
    if c.t<t0: return
    dt=c.t-t0; rnd=random.Random(seed)
    for i in range(n):
        ang=math.radians(rnd.uniform(*spread)); v=rnd.uniform(*speed)
        x=cx+math.cos(ang)*v*dt; y=cy+math.sin(ang)*v*dt+0.5*1500*dt*dt
        w,h=rnd.uniform(9,17),rnd.uniform(5,9); rot=rnd.uniform(0,6.28)+rnd.uniform(-9,9)*dt
        col=PAL[rnd.randrange(len(PAL))]
        if y>H+30 or dt>2.4: continue
        ca,sa=math.cos(rot),math.sin(rot)
        pts=np.array([[(x+px*ca-py*sa)*S,(y+px*sa+py*ca)*S] for px,py in [(-w,-h),(w,-h),(w,h),(-w,h)]],np.int32)
        cv2.fillConvexPoly(c.fr,pts,col,cv2.LINE_AA)
        cv2.polylines(c.fr,[pts],True,INK,max(1,S),cv2.LINE_AA)
def sparkle(c,t0,x,y,r=26,dur=0.7):
    u=(c.t-t0)/dur
    if u<=0 or u>=1: return
    k=math.sin(math.pi*u)*r*c.ex
    pts=np.array([[(x+k*math.cos(t)**3)*S,(y+k*math.sin(t)**3)*S] for t in np.linspace(0,2*math.pi,40,endpoint=False)],np.int32)
    cv2.fillConvexPoly(c.fr,pts,(255,255,255),cv2.LINE_AA); cv2.polylines(c.fr,[pts],True,INK,2*S,cv2.LINE_AA)
def fmt(v,dec=1): return (f"{v:.{dec}f}").replace(".",",")

def bar_sprite(wpx,h,color,r=12):
    w=max(wpx,2*r+2)
    return card(w,h,fill=color,r=r,sh=6,ow=4,pad=10)

# ---------- cartes réutilisables ----------
def row_card(label,sub,glyph,col,w=580,h=96):
    def fn(d,img,x,y,ww,hh):
        icon_box(d,x+18,y+(hh-56)/2,56,col,glyph)
        if sub:
            dtext(d,x+92,y+hh/2-14,label,27,900,INK,"lm"); dtext(d,x+92,y+hh/2+18,sub,19,600,(90,84,72),"lm")
        else: dtext(d,x+92,y+hh/2,label,28,900,INK,"lm")
    return card(w,h,fn=fn)

def mas(expr,h=340,label="4"): return mascot(expr,h,True,label)

# ======================= SCÈNES =======================
def T_s01(): return dict(k=0.1,t1=0.25,t2=0.6,mas=0.5,card=1.0,stamp=cue('s01','rapide'),spark=cue('s01','redoutable'))
def s01(c,T):
    kicker(c,"NOUVELLE SORTIE GOOGLE",T['k'])
    title(c,[[("GEMINI 4",INK)]],T['t1'],y0=250,size=96)
    title(c,[[("NEON",RED)]],T['t2'],y0=372,size=124)
    c.show(SP("m_s01",lambda:mas("wink",400,"4")),430,720,T['mas'],0.6,mode="elastic",bob=5)
    def gem(d,img,x,y,w,h): star4(d,x+w/2,y+h/2,52,BLUE,INK,4)
    c.show(SP("gemcard",lambda:card(150,150,fill=WHITE,r=24,fn=gem)),170,780,T['card'],0.5,rot=-8)
    def stampfn(d,img,x,y,w,h): dtext(d,x+w/2,y+h/2+2,"3× PLUS VITE",30,900,WHITE)
    c.show(SP("stamp_new",lambda:card(270,74,fill=RED,r=16,fn=stampfn)),165,550,T['stamp'],0.4,rot=-10)
    for i,(dx,dy) in enumerate([(-190,-210),(190,-150),(-120,150),(220,170)]):
        sparkle(c,T['spark']+0.12*i,430+dx,720+dy,30)
def E_s01(T): return [(T['k'],'whoosh',.6),(T['t1'],'impact',.9),(T['t2'],'pop',.7),(T['mas'],'pop_lo',.8),(T['card'],'pop',.6),
                      (T['stamp'],'stamp',.9),(T['stamp']+0.05,'ding',.5),(T['spark'],'sparkle',.6)]

def T_s02():
    a=cue('s02','puissance'); return dict(k=0.1,t1=0.25,cards=[a+0.0,a+0.55,a+1.1,a+1.65])
def s02(c,T):
    kicker(c,"C'EST QUOI ?",T['k'])
    title(c,[[("PUISSANT",INK)],[("ET RAPIDE",RED)]],T['t1'],y0=235,size=84)
    items=[("AGENTS & CODE","Conçu pour les tâches complexes","code",YELLOW),
           ("VITESSE ×3","3 fois plus rapide que Carbon","rocket",GREEN),
           ("COÛT RÉDUIT","~60 % du coût par tâche","chart",(255,190,170)),
           ("1M DE TOKENS","Texte, image, audio, vidéo, PDF","ai",(190,215,255))]
    for i,(lab,sub,gl,col) in enumerate(items):
        c.show(SP("s02c%d"%i,lambda l=lab,sb=sub,g=gl,co=col:row_card(l,sb,g,co,h=98)),360,475+i*116,T['cards'][i],0.45,mode="slide")
def E_s02(T): return [(T['k'],'whoosh',.5),(T['t1'],'pop',.7)]+[(t,'tick',.9) for t in T['cards']]

def T_s03():
    a=cue('s03','niveaux')
    return dict(k=0.1,t1=0.25,b=[a,a+0.45,cue('s03','rapide'),cue('s03','extra')],stamp=cue('s03','problèmes'))
def s03(c,T):
    kicker(c,"NOUVEAUTÉ 1 :",T['k'])
    title(c,[[("4 NIVEAUX DE",INK)],[("RÉFLEXION",RED)]],T['t1'],y0=235,size=82)
    levels=[("LOW","Rapide, faible coût",0.26,GREEN),
            ("MEDIUM","Équilibré",0.48,YELLOW),
            ("HIGH","Avancé",0.72,ORANGE),
            ("EXTRA HIGH","Puissance maximale",1.00,RED)]
    X0,SW=80,560
    for i,(lab,sub,frac,col) in enumerate(levels):
        y=465+i*88
        u=ease_out_cubic(c.local(T['b'][i],0.5))
        if u>0:
            wd=max(160,SW*frac*u)
            tc=WHITE if col==RED else INK
            def mk(l=lab,s=sub,w_=int(wd),c_=col,tc_=tc,fr_=frac):
                def fn(d,img,x,y_,ww,hh):
                    dtext(d,x+20,y_+hh/2,l,24,900,tc_,"lm")
                    if fr_>=0.70 and ww>330: dtext(d,x+ww-18,y_+hh/2,s,18,700,tc_,"rm")
                return card(w_,64,fill=c_,r=14,sh=6,fn=fn)
            sp=SP("s3_%d_%d"%(i,int(wd/8)),mk)
            place(c.fr,sp,X0+wd/2,y,1,0,c.ex)
            if frac<0.70 and u>0.85:
                st=SP("s3sub%d"%i,lambda s=sub:text_sprite(s,21,700,(90,84,72)))
                place(c.fr,st,X0+wd+16+st.ax/S-8,y,1,0,c.ex*clamp((u-0.85)/0.15))
    confetti(c,T['stamp'],505,826,40,seed=3)
    def stp(d,img,x,y,w,h): dtext(d,x+w/2,y+h/2+1,"INDEX AA : 61",28,900,INK)
    c.show(SP("s03idx",lambda:card(270,68,fill=YELLOW,r=16,sh=7,fn=stp)),505,826,T['stamp'],0.5,rot=-3,mode="elastic")
def E_s03(T): return [(T['k'],'whoosh',.5),(T['t1'],'pop',.7)]+[(t,'tick',.85) for t in T['b']]+[(T['stamp'],'impact',.8),(T['stamp'],'chime',.7)]

def T_s04():
    return dict(k=0.1,t1=0.25,card=0.9,r=[cue('s04','pilote'),cue('s04','automatise'),cue('s04','résout')])
def s04(c,T):
    kicker(c,"NOUVEAUTÉ 2 :",T['k'])
    title(c,[[("TAILLÉ POUR",INK)],[("LES AGENTS",RED)]],T['t1'],y0=235,size=84)
    rows=["Coding Agent Index : N°1 (58,6)","Zapier AutomationBench : 56,3 %","Terminal-Bench Science : 70,5 %"]
    def build():
        def fn(d,img,x,y,w,h):
            for i,r in enumerate(rows):
                yy=y+62+i*100
                d.rounded_rectangle([(x+22)*S,(yy-34)*S,(x+w-22)*S,(yy+34)*S],14*S,fill=(247,243,232),outline=(220,212,192),width=2*S)
                dtext(d,x+96,yy,r,22,800,INK,"lm")
        return card(590,330,fn=fn)
    c.show(SP("s04card",build),360,585,T['card'],0.5,mode="slide")
    for i,t0 in enumerate(T['r']):
        def mk():
            im=canvas(70,70); d=ImageDraw.Draw(im); check_circle(d,35,35,24); return finish(im,35,35)
        c.show(SP("chk",mk),360-295+22+38,585-165+62+i*100,t0,0.4,mode="elastic")
def E_s04(T): return [(T['k'],'whoosh',.5),(T['t1'],'pop',.7),(T['card'],'swipe',.5)]+[(t,'ding',.8) for t in T['r']]

def T_s05():
    return dict(k=0.1,t1=0.25,card=0.8,badge=cue('s05','1'),num=cue('s05','cache'))
def s05(c,T):
    kicker(c,"NOUVEAUTÉ 3 :",T['k'])
    title(c,[[("CACHE À",INK)],[("−95 %",RED)]],T['t1'],y0=235,size=92)
    def base(d,img,x,y,w,h): dtext(d,x+w/2,y+h-118,"D'ÉCONOMIE EN CACHE",28,900,INK)
    c.show(SP("s05card",lambda:card(580,360,fn=base)),360,640,T['card'],0.5)
    v=95*ease_out_cubic(c.local(T['num'],0.9)) if c.t>=T['num'] else 0
    if c.t>=T['card']+0.25:
        sp=SP("n95_%d"%int(v),lambda:text_sprite(f"−{int(round(v))} %",140,900,RED)); place(c.fr,sp,360,560,1,0,c.ex)
    gx0,gw=105,510
    if c.t>=T['num']:
        place(c.fr,bar_sprite(gw,30,WHITE,r=14),gx0+gw/2,745,1,0,c.ex)
        wd=max(28,gw*0.95*ease_out_cubic(c.local(T['num'],0.9)))
        place(c.fr,SP("g95_%d"%int(wd/4),lambda w_=wd:card(max(w_,30),30,fill=GREEN,r=14,sh=0,ow=4,pad=10)),gx0+wd/2,745,1,0,c.ex)
    def bd(d,img,x,y,w,h): dtext(d,x+w/2,y+h/2+1,"1M TOKENS",24,900,INK)
    c.show(SP("badge_1m",lambda:card(230,56,fill=GREEN,r=14,sh=6,fn=bd)),520,432,T['badge'],0.45,rot=6,mode="elastic")
    c.show(SP("s05sub",lambda:text_sprite("0,15 $ / 1M tokens réutilisés",22,700,(110,102,88))),360,855,T['num']+0.3,0.3,mode="slide")
def E_s05(T): return [(T['k'],'whoosh',.5),(T['t1'],'pop',.7),(T['card'],'pop_lo',.7),(T['badge'],'stamp',.8)]+[(T['num']+i*0.15,'tick',.7) for i in range(6)]+[(T['num']+0.9,'chime',.7)]

def T_s06():
    return dict(k=0.1,t1=0.25,a=cue('s06','place')-0.2,b=cue('s06','Devant'),c=cue('s06','GPT-6.2'))
def s06(c,T):
    kicker(c,"BENCHMARKS",T['k'])
    title(c,[[("N°1 SUR",INK)],[("VALS INDEX",RED)]],T['t1'],y0=235,size=84)
    X0,SW=80,560
    rows=[("GEMINI 4 NEON",70.9,RED,T['a'],WHITE),("CLAUDE OPUS 5.5",70.1,GRAY,T['b'],INK),("GPT-6.2 SOL",66.1,GRAY,T['c'],INK)]
    for i,(lab,val,col,t0,tc) in enumerate(rows):
        y=470+i*140
        c.show(SP("l6"+lab,lambda l=lab:text_sprite(l,24,800,INK)),X0+len(lab)*7.2+10,y,t0-0.15,0.3,mode="slide")
        u=ease_in_out(c.local(t0,1.1))
        if u>0:
            wd=max(30,SW*val/100*u); place(c.fr,bar_sprite(wd,58,col),X0+wd/2,y+62,1,0,c.ex)
            if wd>150:
                txt=fmt(val*u)+" %"; place(c.fr,SP("v6"+txt+lab,lambda t=txt,cl=tc:text_sprite(t,30,900,cl)),X0+wd-62,y+62,1,0,c.ex)
    def crown(d,img,x,y,w,h): dtext(d,x+w/2,y+h/2+1,"N°1",32,900,INK)
    c.show(SP("n1",lambda:card(110,62,fill=YELLOW,r=16,sh=6,fn=crown)),590,452,T['a']+1.2,0.5,rot=8,mode="elastic")
    confetti(c,T['a']+1.15,500,560,70,seed=7)
    sparkle(c,T['a']+1.3,640,500,28)
def E_s06(T): return [(T['k'],'whoosh',.5),(T['t1'],'pop',.7),(T['a'],'riser',.6),(T['a']+1.15,'chime',.8),(T['a']+1.2,'impact',.6),(T['b'],'swipe',.6),(T['c'],'swipe',.6)]

def T_s07():
    return dict(k=0.1,t1=0.25,l=cue('s07','terminal'),r=cue('s07','terminal')+0.35,n1=cue('s07','65,2'),n2=cue('s07','61,5'),vs=cue('s07','devant'))
def s07(c,T):
    kicker(c,"TERMINAL-BENCH 4.1",T['k'])
    title(c,[[("+3,7 POINTS",RED)],[("D'AVANCE",INK)]],T['t1'],y0=235,size=84)
    def left(d,img,x,y,w,h): dtext(d,x+w/2,y+46,"GEMINI 4",24,900,WHITE); dtext(d,x+w/2,y+78,"NEON",24,900,WHITE)
    def right(d,img,x,y,w,h): dtext(d,x+w/2,y+46,"GPT-6.2",24,900,INK); dtext(d,x+w/2,y+78,"SOL",24,900,INK)
    c.show(SP("s07l",lambda:card(280,330,fill=RED,fn=left)),205,620,T['l'],0.5,rot=-3)
    c.show(SP("s07r",lambda:card(280,330,fill=WHITE,fn=right)),515,620,T['r'],0.5,rot=3)
    for key,x,t0,val,col in (("a",205,T['n1'],65.2,WHITE),("b",515,T['n2'],61.5,INK)):
        if c.t>=T['l']+0.3:
            v=val*ease_out_cubic(c.local(t0,0.9)) if c.t>=t0 else 0
            sp=SP("n7%s%d"%(key,int(v*5)),lambda t=fmt(v)+" %",cl=col:text_sprite(t,58,900,cl)); place(c.fr,sp,x,665,1,0,c.ex)
    def vs(d,img,x,y,w,h): dtext(d,x+w/2,y+h/2+1,"VS",30,900,INK)
    c.show(SP("vs",lambda:card(78,78,fill=YELLOW,r=39,sh=6,fn=vs)),360,620,T['vs'],0.45,mode="elastic")
    c.show(SP("s07sub",lambda:text_sprite("Exécution autonome dans le terminal",22,700,(110,102,88))),360,830,T['vs']+0.4,0.3,mode="slide")
def E_s07(T): return [(T['k'],'whoosh',.5),(T['t1'],'pop',.7),(T['l'],'pop_lo',.8),(T['r'],'pop_lo',.8),(T['vs'],'ding',.7)]+[(T['n1']+i*0.14,'tick',.6) for i in range(6)]+[(T['n2']+0.9,'chime',.6)]

def T_s08():
    return dict(k=0.1,t1=0.25,card=0.9,r1=cue('s08','39'),r2=cue('s08','12,8'),bad=cue('s08','12,8')+0.3,mas=cue('s08','sans'))
def s08(c,T):
    kicker(c,"LA LIMITE",T['k'])
    title(c,[[("L'OUTIL FAIT",INK)],[("LA DIFFÉRENCE",RED)]],T['t1'],y0=235,size=78)
    def fn(d,img,x,y,w,h): dtext(d,x+w/2,y+44,"SWE-SWEEP (CODE)",26,900,INK)
    c.show(SP("s08card",lambda:card(590,270,fn=fn)),360,540,T['card'],0.5,mode="slide")
    def r1(d,img,x,y,w,h): dtext(d,x+24,y+h/2,"Avec Antigravity",25,800,INK,"lm"); dtext(d,x+w-24,y+h/2,"39,0 %",30,900,INK,"rm")
    def r2(d,img,x,y,w,h): dtext(d,x+24,y+h/2,"Harnais standard",25,800,WHITE,"lm"); dtext(d,x+w-24,y+h/2,"12,8 %",30,900,WHITE,"rm")
    c.show(SP("s08r1",lambda:card(520,66,fill=GREEN,r=14,sh=5,fn=r1)),360,538,T['r1'],0.4,mode="slide")
    c.show(SP("s08r2",lambda:card(520,66,fill=RED,r=14,sh=5,fn=r2)),360,626,T['r2'],0.4,mode="slide")
    def bd(d,img,x,y,w,h): dtext(d,x+w/2,y+h/2+1,"÷3",34,900,WHITE)
    shake=math.sin((c.t-T['bad'])*40)*5*clamp(1-(c.t-T['bad'])/0.6) if c.t>T['bad'] else 0
    c.show(SP("s08bad",lambda:card(130,62,fill=INK,r=14,sh=6,fn=bd)),615+shake,402,T['bad'],0.45,rot=8,mode="elastic")
    c.show(SP("m_s08",lambda:mas("worry",240,"4")),560,800,T['mas'],0.5,mode="elastic",bob=3)
def E_s08(T): return [(T['k'],'whoosh',.5),(T['t1'],'pop',.7),(T['card'],'swipe',.5),(T['r1'],'tick',.9),(T['r2'],'tick',.9),(T['bad'],'fail',.9),(T['bad'],'stamp',.7)]

def T_s09():
    return dict(k=0.1,t1=0.25,l=cue('s09','3\u00a0$'),r=cue('s09','15\u00a0$'),cache=cue('s09','0,15\u00a0$'))
def s09(c,T):
    kicker(c,"PAR MILLION DE TOKENS",T['k'])
    title(c,[[("TARIFS ",INK),("API",RED)]],T['t1'],y0=250,size=92)
    def hdr(txt):
        def f(d,img,x,y,w,h): dtext(d,x+w/2,y+44,txt,26,900,INK)
        return f
    for key,x,t0,lab,val in (("l",205,T['l'],"ENTRÉE",3),("r",515,T['r'],"SORTIE",15)):
        c.show(SP("s09"+key,lambda l=lab:card(280,300,fn=hdr(l))),x,600,t0,0.5,rot=(-2 if key=="l" else 2))
        if c.t>=t0+0.25:
            sp=SP("n9%s%d"%(key,val),lambda t=f"{val} $":text_sprite(t,110,900,INK)); place(c.fr,sp,x,615,1,0,c.ex)
            sp2=SP("tg9"+key,lambda:text_sprite("STANDARD",24,900,(110,102,88))); place(c.fr,sp2,x,720,1,0,c.ex)
    def pr(d,img,x,y,w,h): dtext(d,x+w/2,y+h/2+1,"CACHE : 0,15 $ / 1M (−95 %)",25,900,INK)
    c.show(SP("s09tag",lambda:card(520,68,fill=GREEN,r=16,sh=7,fn=pr)),360,848,T['cache'],0.5,rot=-2,mode="elastic")
def E_s09(T): return [(T['k'],'whoosh',.5),(T['t1'],'pop',.7),(T['l'],'coin',.8),(T['r'],'coin',.8),(T['cache'],'stamp',.9),(T['cache']+0.08,'chime',.7)]

def T_s10():
    return dict(k=0.1,t1=0.25,c=[cue('s10','API'),cue('s10','Google'),cue('s10','Antigravity'),cue('s10','application')])
def s10(c,T):
    kicker(c,"OÙ L'ESSAYER ?",T['k'])
    title(c,[[("DISPONIBLE",RED)],[("MAINTENANT",INK)]],T['t1'],y0=235,size=84)
    items=[("API GEMINI","Offre payante (pas de palier gratuit)","api",YELLOW),
           ("GOOGLE AI STUDIO","Tests & réglages de réflexion","ai",GREEN),
           ("ANTIGRAVITY","Environnement d'agent optimisé","rocket",(255,190,170)),
           ("APP GEMINI","Abonnés AI Pro et Ultra","star",(190,215,255))]
    for i,(l,sb,g,col) in enumerate(items):
        c.show(SP("s10c%d"%i,lambda l=l,sb=sb,g=g,co=col:row_card(l,sb,g,co,h=102)),360,470+i*122,T['c'][i],0.45,mode="slide")
def E_s10(T): return [(T['k'],'whoosh',.5),(T['t1'],'pop',.7)]+[(t,'tick',.9) for t in T['c']]

def T_s11():
    return dict(k=0.1,t1=0.25,b=cue('s11','quotidien'),m=cue('s11','extra'))
def s11(c,T):
    kicker(c,"MON CONSEIL",T['k'])
    title(c,[[("BIEN DOSER",INK)],[("LA RÉFLEXION",RED)]],T['t1'],y0=235,size=80)
    def fn(d,img,x,y,w,h):
        dtext(d,x+w/2,y+h/2-26,"Medium au quotidien",34,800,INK); dtext(d,x+w/2,y+h/2+26,"Extra High sur les bugs !",34,800,INK)
    c.show(SP("s11b",lambda:card(520,170,fill=GREEN,r=26,fn=fn)),380,565,T['b'],0.5,mode="elastic")
    def glass():
        im=canvas(140,140); d=ImageDraw.Draw(im)
        d.line([(78*S,78*S),(118*S,118*S)],fill=INK,width=16*S)
        d.ellipse([22*S,22*S,88*S,88*S],fill=(255,255,255,200),outline=INK,width=9*S); return finish(im,70,70)
    c.show(SP("glass",glass),600,500,T['m'],0.5,rot=-15,mode="elastic",bob=4)
    c.show(SP("m_s11",lambda:mas("wink",250,"4")),175,795,T['m'],0.5,mode="elastic",bob=4)
def E_s11(T): return [(T['k'],'whoosh',.5),(T['t1'],'pop',.7),(T['b'],'pop',.8),(T['m'],'ding',.7)]

def T_s12(): return dict(t1=0.35,t2=0.6,tag=1.3,btn=cue('s12','Digital')+0.2,mas=0.9)
def s12(c,T):
    sz1=fit_line([("DIGITAL",WHITE)],118,600); sz2=fit_line([("SOLUTIONS",WHITE)],118,620)
    c.show(SP("d1",lambda:multi_text([("DIGITAL",WHITE)],sz1,900)),360,250,T['t1'],0.5)
    c.show(SP("d2",lambda:multi_text([("SOLUTIONS",WHITE)],sz2,900)),360,365,T['t2'],0.5)
    def tg(d,img,x,y,w,h): dtext(d,x+w/2,y+h/2+1,"Actus, astuces & prompts IA",26,800,INK)
    c.show(SP("tag12",lambda:card(520,66,fill=WHITE,r=18,sh=7,fn=tg)),360,480,T['tag'],0.45,mode="slide")
    def bt(d,img,x,y,w,h): dtext(d,x+w/2,y+h/2+1,"S'ABONNER",32,900,WHITE)
    pulse=1+0.05*math.sin((c.t-T['btn'])*7) if c.t>T['btn'] else 1
    c.show(SP("btn12",lambda:card(300,78,fill=INK,r=39,sh=0,ow=0,fn=bt)),360,590,T['btn'],0.45,scale=pulse,mode="elastic")
    c.show(SP("m_s12",lambda:mas("happy",400,"IA")),360,880,T['mas'],0.6,mode="elastic",bob=5)
    confetti(c,0.3,360,700,60,seed=11,spread=(-130,-50),speed=(500,1000))
def E_s12(T): return [(T['t1'],'impact',.9),(T['t2'],'pop',.8),(T['tag'],'swipe',.6),(T['btn'],'coin',.8),(T['mas'],'pop_lo',.8),(0.3,'chime',.8)]

SCENE_FN={s['id']:globals()[s['id']] for s in SC}
SCENE_T={s['id']:globals()['T_'+s['id']]() for s in SC}
SCENE_E={s['id']:globals()['E_'+s['id']](SCENE_T[s['id']]) for s in SC}
