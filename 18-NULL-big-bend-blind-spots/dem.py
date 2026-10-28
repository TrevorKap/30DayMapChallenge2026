import requests, numpy as np, math, io
from PIL import Image
Z=12
W,S,E,N=-103.80,28.85,-102.75,29.80
def tx(lon): return (lon+180)/360*2**Z
def ty(lat): r=math.radians(lat); return (1-math.asinh(math.tan(r))/math.pi)/2*2**Z
x0,x1=int(tx(W)),int(tx(E)); y0,y1=int(ty(N)),int(ty(S))
out=np.zeros(((y1-y0+1)*256,(x1-x0+1)*256),np.float32)
for x in range(x0,x1+1):
    for y in range(y0,y1+1):
        r=requests.get(f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{Z}/{x}/{y}.png",timeout=60)
        a=np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"),np.float32)
        out[(y-y0)*256:(y-y0+1)*256,(x-x0)*256:(x-x0+1)*256]=a[...,0]*256+a[...,1]+a[...,2]/256-32768
def lon(px): return (x0+px/256)/2**Z*360-180
def lat(py): return math.degrees(math.atan(math.sinh(math.pi*(1-2*(y0+py/256)/2**Z))))
np.save("data/dem.npy",out)
# bounds of the mosaic (web-mercator aligned)
H,Wd=out.shape
print(out.shape,out.min(),out.max(),"W",lon(0),"E",lon(Wd),"N",lat(0),"S",lat(H))
open("data/dem_meta.txt","w").write(f"{x0} {y0} {Z}")
