import json, math, numpy as np
g=json.load(open("data/grid.json")); m=json.load(open("measured.json"))
nx,ny=g["nx"],g["ny"]
P={"t":[-10,-12,-13,-13,-11,-7,-2,2,4,3,1,1,1,1,1,2,3,4,5,4,2,0,-3,-6],"a":[-22,-24,-24,-24,-22,-18,-8,0,5,6,6,5,5,5,5,5,5,4,3,1,-3,-10,-16,-20],"r":[-12,-14,-14,-12,-8,-3,0,1,2,2,2,2,2,2,2,2,3,3,3,2,1,0,-4,-8],"b":[-8,-9,-9,-9,-8,-6,-2,1,2,2,2,2,2,2,2,2,2,2,2,1,0,-2,-5,-7]}
off={k:[v-10*math.log10(np.mean(10**(np.array(p)/10))) for v in p] for k,p in P.items()}
def day(i):  # energy mean 9:00-19:59
    e=0
    for h in range(9,20):
        e+=sum(10**((g[k][i]/10+off[k][h])/10) for k in "tarb")
    return 10*math.log10(e/11)
res=[]
for n,t,lat,lon,hi,lo in m["sites"]:
    x=int((lon-g["w"])/(g["e"]-g["w"])*nx); y=int((g["n"]-lat)/(g["n"]-g["s"])*ny)
    mod=day(y*nx+x); meas=(hi+lo)/2; res.append((n,meas,mod)); print(f"{n:28s} meas {meas:5.1f}  model {mod:5.1f}  d {mod-meas:+5.1f}")
a=np.array([(r[1],r[2]) for r in res]); d=a[:,1]-a[:,0]
print("bias",d.mean().round(2),"rmse",np.sqrt((d**2).mean()).round(2),"r",np.corrcoef(a.T)[0,1].round(2))

feats=[]
for (n,t,lat,lon,hi,lo),(_,meas,mod) in zip(m["sites"],res):
    feats.append({"type":"Feature","properties":{"name":n,"kind":t,"hi":hi,"lo":lo,"mean":round(meas,1),"mod":round(mod,1)},"geometry":{"type":"Point","coordinates":[lon,lat]}})
json.dump({"type":"FeatureCollection","features":feats,"stats":{"n":len(res),"bias":round(float(d.mean()),1),"rmse":round(float(np.sqrt((d**2).mean())),1),"r":round(float(np.corrcoef(a.T)[0,1]),2),"source":"Haq et al. 2012, J. Environ. Sci. & Natural Resources 5(1):9-17"}},open("data/measured.geojson","w"),separators=(",",":"))
