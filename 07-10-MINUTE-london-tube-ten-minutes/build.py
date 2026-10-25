import json,math,re
raw=json.load(open('data/raw.json'))['elements'];stops={e['id']:e for e in json.load(open('data/stops.json'))['elements']}
th=json.load(open('data/thames.json'))['elements']
def hav(a,b):
    R=6371000;p1,p2=math.radians(a[1]),math.radians(b[1]);dl=math.radians(b[0]-a[0]);dp=p2-p1
    h=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2;return 2*R*math.asin(math.sqrt(h))
LINES={'Bakerloo':'#B36305','Central':'#E32017','Circle':'#FFD300','District':'#00782A','Hammersmith & City':'#F3A9BB','Jubilee':'#A0A5A9','Metropolitan':'#9B0056','Northern':'#000000','Piccadilly':'#003688','Victoria':'#0098D4','Waterloo & City':'#95CDBA'}
def stitch(rel):
    path=[]
    for m in rel['members']:
        if m['type']!='way' or m.get('role') not in ('',None) or 'geometry' not in m:continue
        g=[(p['lon'],p['lat']) for p in m['geometry']]
        if not path:path=g;continue
        if hav(path[-1],g[0])<=hav(path[-1],g[-1]):pass
        else:g=g[::-1]
        path+=g if hav(path[-1],g[0])>1 else g[1:]
    return path
ways={};routes=[];seen=set()
for rel in raw:
    ln=rel['tags'].get('line') or rel['tags'].get('ref')
    if ln not in LINES or 'sidings' in rel['tags'].get('name',''):continue
    for m in rel['members']:
        if m['type']=='way' and 'geometry' in m and m['ref'] not in ways.get(ln,{}):
            ways.setdefault(ln,{})[m['ref']]=[[round(p['lon'],4),round(p['lat'],4)] for p in m['geometry']]
    key=(rel['tags']['name'])
    if key in seen:continue
    seen.add(key)
    p=stitch(rel)
    if len(p)<5:continue
    # drop jumps (gaps >600 m) by keeping the longest continuous piece
    segs=[[p[0]]]
    for a,b in zip(p,p[1:]):
        if hav(a,b)>600:segs.append([b])
        else:segs[-1].append(b)
    p=max(segs,key=lambda s:sum(hav(a,b) for a,b in zip(s,s[1:])))
    cum=[0]
    for a,b in zip(p,p[1:]):cum.append(cum[-1]+hav(a,b))
    st=[];last=0
    for m in rel['members']:
        if m['type']=='node' and m['ref'] in stops and 'name' in stops[m['ref']].get('tags',{}):
            pt=(m['lon'],m['lat'])
            i=min(range(len(p)),key=lambda j:(hav(p[j],pt)))
            if hav(p[i],pt)<250:st.append([stops[m['ref']]['tags']['name'],round(cum[i])])
    st.sort(key=lambda s:s[1])
    routes.append({'ways':{m['ref'] for m in rel['members'] if m['type']=='way'},'line':ln,'name':rel['tags']['name'],'len':round(cum[-1]),'p':[[round(x,4),round(y,4)] for x,y in p],'cum':[round(c) for c in cum],'stops':st})
# drop short partial routes per line
mx={}
for r in routes:mx[r['line']]=max(mx.get(r['line'],0),r['len'])
routes=[r for r in routes if r['len']>=0.35*mx[r['line']]]
routes.sort(key=lambda r:-r['len']);keep=[];cov={}
for r in routes:
    c=cov.setdefault(r['line'],set());new=len(r['ways']-c)/max(1,len(r['ways']))
    if new>=0.15:keep.append(r);c|=r['ways']
routes=keep
for r in routes:del r['ways']
# stations by name
st={}
for r in raw:
    ln=r['tags'].get('line') or r['tags'].get('ref')
    if ln not in LINES:continue
    for m in r['members']:
        if m['type']=='node' and m['ref'] in stops and 'name' in stops[m['ref']].get('tags',{}):
            n=stops[m['ref']]['tags']['name'];s=st.setdefault(n,{'n':n,'x':0,'y':0,'c':0,'l':set()})
            s['x']+=m['lon'];s['y']+=m['lat'];s['c']+=1;s['l'].add(ln)
stations=[{'n':s['n'],'ll':[round(s['x']/s['c'],5),round(s['y']/s['c'],5)],'l':sorted(s['l'])} for s in st.values()]
thames=[[[round(p['lon'],4),round(p['lat'],4)] for p in w['geometry']] for w in th]
out={'lines':[{'n':k,'c':v,'ways':list(ways.get(k,{}).values())} for k,v in LINES.items()],'routes':routes,'stations':stations,'thames':thames}
json.dump(out,open('data/network.json','w'),separators=(',',':'))
import os
print(os.path.getsize('data/network.json')//1024,'KB',len(routes),'routes',len(stations),'stations')
for r in routes:print(r['line'],r['name'][:40],r['len'],len(r['stops']))
