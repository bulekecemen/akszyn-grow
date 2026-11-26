from pathlib import Path
OUT = Path(__file__).resolve().parent.parent / "assets"
from PIL import Image, ImageDraw
S=16; N=64*S
def P(*pts): return [(x*S,y*S) for x,y in pts]
def curve(a,c,b,n=20):
    return [((1-t)**2*a[0]+2*(1-t)*t*c[0]+t*t*b[0],(1-t)**2*a[1]+2*(1-t)*t*c[1]+t*t*b[1]) for t in [i/n for i in range(n+1)]]
def stroke(d,pts,w):
    pts=P(*pts); d.line(pts,fill=255,width=int(w*S),joint="curve")
    for x,y in pts: r=w*S/2; d.ellipse([x-r,y-r,x+r,y+r],fill=255)
def mark(tile):
    mask=Image.new("L",(N,N),0); d=ImageDraw.Draw(mask)
    stroke(d,[(9,55),(28.5,11.5)]+curve((28.5,11.5),(32,4.5),(35.5,11.5))+[(55,55)],6.5)
    stroke(d,[(8,40),(19,40),(24.5,32),(30.5,44),(37.5,30),(54,13.5)],4.5)
    stroke(d,[(45.5,13.5),(54,13.5),(54,22)],4.5)
    grad=Image.new("RGBA",(N,N))
    a=(124,92,252); b=(34,211,238); gp=grad.load()
    for y in range(N):
        for x in range(0,N):
            t=min(1,max(0,((x)+(N-y))/(2*N)))
            gp[x,y]=tuple(int(a[i]+(b[i]-a[i])*t) for i in range(3))+(255,)
    base=Image.new("RGBA",(N,N),(0,0,0,0))
    if tile:
        tm=Image.new("L",(N,N),0); ImageDraw.Draw(tm).rounded_rectangle([0,0,N-1,N-1],radius=14*S,fill=255)
        base.paste((14,17,32,255),mask=tm)
        sm=mask.resize((N,N)); 
        inner=Image.new("RGBA",(N,N),(0,0,0,0)); inner.paste(grad,mask=mask)
        inner=inner.resize((int(N*.78),int(N*.78)),Image.LANCZOS)
        base.alpha_composite(inner,(int(N*.11),int(N*.11)))
    else:
        base.paste(grad,mask=mask)
    return base
for name,tile,sz in [("logo-mark.png",False,512),("favicon.png",True,256),("apple-touch-icon.png",True,180)]:
    mark(tile).resize((sz,sz),Image.LANCZOS).save(OUT / name)
