import math, pathlib, numpy as np, cv2
from PIL import Image, ImageDraw, ImageFont

W,H,S,FPS=720,1280,2,30
FW,FH=W*S,H*S
_SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
_FONT_CANDIDATES = [
    pathlib.Path.cwd() / "fonts" / "Montserrat[wght].ttf",
    _SCRIPT_DIR.parent / "fonts" / "Montserrat[wght].ttf",
    pathlib.Path(r"C:\Users\HOUNDJO\Downloads\video-tiktok\fonts\Montserrat[wght].ttf"),
    pathlib.Path("/usr/share/fonts/truetype/google-fonts/ofl/montserrat/Montserrat[wght].ttf"),
]
FONT = next((str(p) for p in _FONT_CANDIDATES if p.exists()), str(_FONT_CANDIDATES[1]))
BG=(244,237,221); GRID=(230,221,202); INK=(18,18,18); RED=(222,56,36); ORANGE=(255,138,36)
WHITE=(255,255,255); GREEN=(196,236,172); YELLOW=(247,201,72); GRAY=(208,201,185); BLUE=(70,110,240)
SKIN=(150,98,66); DARK=(26,24,24)

_fc={}
def font(size,weight=800):
    k=(size,weight)
    if k not in _fc:
        f=ImageFont.truetype(FONT,int(round(size*S))); f.set_variation_by_axes([weight]); _fc[k]=f
    return _fc[k]

def clamp(x,a=0.0,b=1.0): return max(a,min(b,x))
def ease_out_back(u,k=1.9):
    u=clamp(u); return 1+(k+1)*(u-1)**3+k*(u-1)**2
def ease_out_cubic(u): u=clamp(u); return 1-(1-u)**3
def ease_in_out(u): u=clamp(u); return 3*u*u-2*u*u*u
def ease_out_elastic(u):
    u=clamp(u)
    if u in (0,1): return u
    return 2**(-9*u)*math.sin((u*10-0.75)*2*math.pi/3)+1

class Sprite:
    def __init__(s,img,ax,ay): s.img,s.ax,s.ay=img,ax,ay
def _premult(arr):
    a=arr[...,3:4].astype(np.uint16); o=arr.copy(); o[...,:3]=(arr[...,:3].astype(np.uint16)*a//255).astype(np.uint8); return o
def canvas(w,h): return Image.new("RGBA",(int(w*S),int(h*S)),(0,0,0,0))
def finish(img,ax,ay): return Sprite(_premult(np.array(img)),ax*S,ay*S)

def blend(fr,im,x,y,alpha=1.0):
    h,w=im.shape[:2]
    x0,y0=max(x,0),max(y,0); x1,y1=min(x+w,FW),min(y+h,FH)
    if x0>=x1 or y0>=y1: return
    s=im[y0-y:y1-y,x0-x:x1-x]
    d=fr[y0:y1,x0:x1]
    s16=s.astype(np.uint16)
    if alpha<0.999: s16=(s16*int(alpha*256))>>8
    a=s16[...,3:4]
    out=s16[...,:3]+(d.astype(np.uint16)*(255-a))//255
    fr[y0:y1,x0:x1]=np.minimum(out,255).astype(np.uint8)

def place(fr,sp,cx,cy,scale=1.0,rot=0.0,alpha=1.0,sy=None):
    if alpha<=0.004 or scale<=0.01: return
    h,w=sp.img.shape[:2]; ax,ay=sp.ax,sp.ay
    if abs(rot)<0.05:
        sx_=scale; sy_=scale if sy is None else sy
        nw,nh=max(1,int(round(w*sx_))),max(1,int(round(h*sy_)))
        im=sp.img if (nw==w and nh==h) else cv2.resize(sp.img,(nw,nh),interpolation=cv2.INTER_AREA if sx_<1 else cv2.INTER_LINEAR)
        x=int(round(cx*S-ax*sx_)); y=int(round(cy*S-ay*sy_))
    else:
        M=cv2.getRotationMatrix2D((ax,ay),rot,scale)
        cs=np.array([[0,0,1],[w,0,1],[w,h,1],[0,h,1]],float)@M.T
        mnx,mny=cs.min(0); mxx,mxy=cs.max(0)
        nw,nh=int(math.ceil(mxx-mnx)),int(math.ceil(mxy-mny))
        M[0,2]-=mnx; M[1,2]-=mny
        im=cv2.warpAffine(sp.img,M,(nw,nh),flags=cv2.INTER_LINEAR,borderValue=(0,0,0,0))
        x=int(round(cx*S-(ax-mnx))); y=int(round(cy*S-(ay-mny)))
    blend(fr,im,x,y,alpha)

# ---------- éléments graphiques ----------
def text_sprite(txt,size,weight=800,color=INK,pad=8):
    f=font(size,weight); w=f.getlength(txt)/S; h=size*1.3
    img=canvas(w+pad*2,h+pad*2); d=ImageDraw.Draw(img)
    d.text(((w/2+pad)*S,(h/2+pad)*S),txt,font=f,fill=color,anchor="mm")
    return finish(img,w/2+pad,h/2+pad)

def multi_text(parts,size,weight=900,pad=8):
    """parts = [(texte,couleur),...] sur une ligne, centrée"""
    f=font(size,weight); ws=[f.getlength(t)/S for t,_ in parts]; w=sum(ws); h=size*1.3
    img=canvas(w+pad*2,h+pad*2); d=ImageDraw.Draw(img); x=pad
    for (t,c),wd in zip(parts,ws):
        d.text((x*S,(h/2+pad)*S),t,font=f,fill=c,anchor="lm"); x+=wd
    return finish(img,w/2+pad,h/2+pad)

def card(w,h,fill=WHITE,r=16,sh=8,ow=4,fn=None,pad=14):
    cw=w+sh+pad*2; ch=h+sh+pad*2
    img=canvas(cw,ch); d=ImageDraw.Draw(img); x0=y0=pad
    d.rounded_rectangle([(x0+sh)*S,(y0+sh)*S,(x0+sh+w)*S,(y0+sh+h)*S],r*S,fill=INK)
    d.rounded_rectangle([x0*S,y0*S,(x0+w)*S,(y0+h)*S],r*S,fill=fill,outline=INK,width=ow*S)
    if fn: fn(d,img,x0,y0,w,h)
    return finish(img,x0+w/2,y0+h/2)

def dtext(d,x,y,txt,size,weight=800,fill=INK,anchor="mm"):
    d.text((x*S,y*S),txt,font=font(size,weight),fill=fill,anchor=anchor)

def star4(d,cx,cy,r,fill,outline=None,ow=3):
    pts=[]
    for i in range(48):
        t=i/48*2*math.pi; pts.append(((cx+r*math.cos(t)**3)*S,(cy+r*math.sin(t)**3)*S))
    d.polygon(pts,fill=fill,outline=outline,width=ow*S if outline else 0)

def icon_box(d,x,y,size,fill,glyph):
    d.rounded_rectangle([x*S,y*S,(x+size)*S,(y+size)*S],10*S,fill=fill,outline=INK,width=3*S)
    cx,cy=x+size/2,y+size/2; u=size/56
    if glyph=="code": dtext(d,cx,cy,"</>",22*u+4,900,INK)
    elif glyph=="api": dtext(d,cx,cy,"{ }",22*u+4,900,INK)
    elif glyph=="ai": dtext(d,cx,cy,"AI",24*u+3,900,INK)
    elif glyph=="chart":
        for i,hh in enumerate((14,24,34)):
            d.rectangle([(cx-17*u+i*13*u)*S,(cy+16*u-hh*u)*S,(cx-17*u+i*13*u+9*u)*S,(cy+16*u)*S],fill=INK)
    elif glyph=="shield":
        pts=[(cx,cy-20*u),(cx+17*u,cy-13*u),(cx+15*u,cy+8*u),(cx,cy+21*u),(cx-15*u,cy+8*u),(cx-17*u,cy-13*u)]
        d.polygon([(a*S,b*S) for a,b in pts],fill=INK)
        d.line([((cx-8*u)*S,cy*S),((cx-2*u)*S,(cy+7*u)*S),((cx+9*u)*S,(cy-6*u)*S)],fill=fill,width=int(4*u*S),joint="curve")
    elif glyph=="flask":
        pts=[(cx-6*u,cy-20*u),(cx+6*u,cy-20*u),(cx+6*u,cy-6*u),(cx+19*u,cy+17*u),(cx-19*u,cy+17*u),(cx-6*u,cy-6*u)]
        d.polygon([(a*S,b*S) for a,b in pts],fill=INK)
        d.polygon([((cx-12*u)*S,(cy+8*u)*S),((cx+12*u)*S,(cy+8*u)*S),((cx+15*u)*S,(cy+14*u)*S),((cx-15*u)*S,(cy+14*u)*S)],fill=fill)
    elif glyph=="star": star4(d,cx,cy,19*u,INK)
    elif glyph=="rocket":
        d.polygon([(a*S,b*S) for a,b in [(cx,cy-20*u),(cx+17*u,cy+2*u),(cx+7*u,cy+2*u),(cx+7*u,cy+19*u),(cx-7*u,cy+19*u),(cx-7*u,cy+2*u),(cx-17*u,cy+2*u)]],fill=INK)
    elif glyph=="phone":
        d.rounded_rectangle([(cx-11*u)*S,(cy-19*u)*S,(cx+11*u)*S,(cy+19*u)*S],5*S,fill=INK)
        d.rounded_rectangle([(cx-8*u)*S,(cy-14*u)*S,(cx+8*u)*S,(cy+12*u)*S],2*S,fill=fill)

def check_circle(d,cx,cy,r,fill=GREEN):
    d.ellipse([(cx-r)*S,(cy-r)*S,(cx+r)*S,(cy+r)*S],fill=fill,outline=INK,width=3*S)
    d.line([((cx-r*.45)*S,cy*S),((cx-r*.1)*S,(cy+r*.38)*S),((cx+r*.5)*S,(cy-r*.34)*S)],fill=INK,width=int(r*.28*S),joint="curve")

# ---------- mascotte ----------
def mascot(expr="smug",height=330,holding=True,label="4"):
    K=4; DW,DH=500,600
    im=Image.new("RGBA",(DW*K,DH*K),(0,0,0,0)); d=ImageDraw.Draw(im)
    def rr(b,r,fill,ow=8): d.rounded_rectangle([v*K for v in b],r*K,fill=fill,outline=INK,width=ow*K)
    def el(b,fill,ow=8): d.ellipse([v*K for v in b],fill=fill,outline=INK,width=ow*K)
    # jambes + chaussures
    rr((140,470,190,545),14,DARK); rr((230,470,280,545),14,DARK)
    rr((125,525,200,570),18,(240,240,240)); rr((220,525,295,570),18,(240,240,240))
    # corps (sweat orange)
    rr((105,300,315,500),38,ORANGE)
    d.line([v*K for v in (210,330,210,400)],fill=INK,width=6*K)
    # bras gauche
    rr((60,330,125,470),30,ORANGE); el((62,448,120,500),SKIN)
    # bras droit + tablette
    if holding:
        rr((295,345,360,470),30,ORANGE); el((282,452,340,508),SKIN)
        tab=Image.new("RGBA",(150*K,170*K),(0,0,0,0)); td=ImageDraw.Draw(tab)
        td.rounded_rectangle([0,0,150*K-1,170*K-1],18*K,fill=YELLOW,outline=INK,width=8*K)
        td.text((75*K,85*K),label,font=_bigfont(100*K),fill=INK,anchor="mm")
        tab=tab.rotate(-8,expand=True,resample=Image.BICUBIC)
        im.alpha_composite(tab,(int(262*K),int(372*K)))
        el((256,470,300,512),SKIN)
    else:
        rr((295,330,360,470),30,ORANGE); el((298,448,356,500),SKIN)
    # tête
    el((95,50,325,320),SKIN)
    el((75,170,115,235),SKIN,6); el((305,170,345,235),SKIN,6)
    # cheveux
    d.pieslice([v*K for v in (95,50,325,300)],180,360,fill=DARK,outline=INK,width=8*K)
    rr((98,60,322,125),30,DARK,0)
    d.arc([v*K for v in (95,50,325,300)],180,360,fill=INK,width=8*K)
    # lunettes
    for cx in (160,260):
        d.ellipse([(cx-40)*K,(190-40)*K,(cx+40)*K,(190+40)*K],fill=(255,255,255,70),outline=INK,width=6*K)
    d.line([200*K,188*K,220*K,188*K],fill=INK,width=6*K)
    # yeux + bouche selon l'expression
    def eye(cx,kind):
        if kind=="smug":
            el((cx-15,185,cx+15,215),(255,255,255),5); d.ellipse([(cx-7)*K,193*K,(cx+7)*K,(207)*K],fill=INK)
            d.rectangle([(cx-18)*K,170*K,(cx+18)*K,194*K],fill=SKIN); d.line([(cx-18)*K,194*K,(cx+18)*K,194*K],fill=INK,width=6*K)
        elif kind=="happy":
            d.arc([(cx-16)*K,184*K,(cx+16)*K,214*K],200,340,fill=INK,width=7*K)
        elif kind=="worry":
            el((cx-14,176,cx+14,208),(255,255,255),5); d.ellipse([(cx-6)*K,186*K,(cx+6)*K,200*K],fill=INK)
        elif kind=="wink":
            d.arc([(cx-16)*K,184*K,(cx+16)*K,214*K],200,340,fill=INK,width=7*K)
    ek={"smug":("smug","smug"),"happy":("happy","happy"),"worry":("worry","worry"),"wink":("happy","wink")}[expr]
    eye(160,ek[0]); eye(260,ek[1])
    if expr=="smug":
        d.line([(185*K,268*K),(210*K,274*K),(238*K,262*K)],fill=INK,width=7*K,joint="curve")
        d.line([(120*K,150*K),(185*K,162*K)],fill=INK,width=8*K); d.line([(235*K,162*K),(300*K,150*K)],fill=INK,width=8*K)
    elif expr in("happy","wink"):
        d.pieslice([185*K,240*K,235*K,292*K],0,180,fill=(150,30,30),outline=INK,width=6*K)
        d.chord([190*K,241*K,230*K,258*K],0,180,fill=(255,255,255))
        d.line([(125*K,145*K),(190*K,140*K)],fill=INK,width=8*K); d.line([(230*K,140*K),(295*K,145*K)],fill=INK,width=8*K)
    else:
        pts=[(180*K,272*K),(195*K,264*K),(210*K,272*K),(225*K,264*K),(240*K,272*K)]
        d.line(pts,fill=INK,width=7*K,joint="curve")
        d.line([(135*K,160*K),(185*K,145*K)],fill=INK,width=8*K); d.line([(235*K,145*K),(285*K,160*K)],fill=INK,width=8*K)
        d.polygon([(318*K,70*K),(342*K,110*K),(294*K,110*K)],fill=(120,190,255),outline=INK)
        d.ellipse([294*K,95*K,342*K,130*K],fill=(120,190,255),outline=INK,width=5*K)
    # contour "sticker" blanc + noir
    a=np.array(im)[...,3]
    def dil(m,px): k=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*px+1,2*px+1)); return cv2.dilate(m,k)
    wh=dil(a,10*K//2*2//2); bl=dil(a,(10+5)*K//2*2//2)
    out=np.zeros_like(np.array(im))
    out[bl>0]=(*INK,255); out[wh>0]=(255,255,255,255)
    out=Image.fromarray(out); out.alpha_composite(im)
    pad=20*K
    bbox=out.getbbox(); out=out.crop(bbox)
    sc=height*S/out.height; out=out.resize((int(out.width*sc),int(out.height*sc)),Image.LANCZOS)
    return Sprite(_premult(np.array(out)),out.width/2,out.height/2)

def _bigfont(px):
    f=ImageFont.truetype(FONT,int(px)); f.set_variation_by_axes([900]); return f
