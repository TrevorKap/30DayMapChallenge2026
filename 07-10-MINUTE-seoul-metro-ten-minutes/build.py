import json,math,os
ld=lambda f:json.load(open(f'data/{f}.json',encoding='utf-8'))
rels={e['id']:e for f in ('raw','raw2') for e in ld(f)['elements']}.values()
stops={e['id']:e for e in ld('stops')['elements']}
river=[]  # Han fragment dropped: Overpass returned one partial way
BB=(126.55,37.2,127.45,37.95)
inb=lambda p:BB[0]<=p[0]<=BB[2] and BB[1]<=p[1]<=BB[3]
def hav(a,b):
    R=6371000;p1,p2=math.radians(a[1]),math.radians(b[1]);dl=math.radians(b[0]-a[0]);dp=p2-p1
    h=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2;return 2*R*math.asin(math.sqrt(h))
LINES=[('Line 1','#004A85'),('Line 2','#00A23F'),('Line 3','#ED6C00'),('Line 4','#009BCE'),('Line 5','#794698'),('Line 6','#7C4932'),('Line 7','#6E7E31'),('Line 8','#D11D70'),('Line 9','#A49D87'),
 ('Gyeongui-Jungang','#6AC2B3'),('Suin-Bundang','#ECA300'),('Shinbundang','#B81B30'),('AREX','#0079AC'),('Gyeongchun','#007A62'),('Seohae','#5EAC41'),('Gyeonggang','#0B318F'),('Uijeongbu LRT','#F0831E'),('U-i LRT','#BACC50'),('Sillim','#6789CA'),('Gimpo Goldline','#957326'),('Incheon 1','#B4C7E7')]
COL=dict(LINES)
REF={**{str(i):f'Line {i}' for i in range(1,10)},'인천1':'Incheon 1','U':'Uijeongbu LRT','W':'U-i LRT','공항철도':'AREX','AREX':'AREX','수인·분당':'Suin-Bundang','경의·중앙':'Gyeongui-Jungang','경춘':'Gyeongchun','서해':'Seohae','경강':'Gyeonggang','신분당':'Shinbundang','Silim':'Sillim','김포 골드라인':'Gimpo Goldline'}
def line_of(t):
    if '의정부경전철' in t.get('name',''):return 'Uijeongbu LRT'
    return REF.get(t.get('ref'))
import networkx as nx
def route_path(rel):
    G=nx.Graph()
    for m in rel['members']:
        if m['type']!='way' or 'geometry' not in m:continue
        g=[(p['lon'],p['lat']) for p in m['geometry']]
        for u,v in zip(g,g[1:]):
            if u!=v:G.add_edge(u,v,weight=hav(u,v))
    if not G.number_of_nodes():return [],[]
    nodes=list(G.nodes);seq=[];sn=[]
    for m in rel['members']:
        if m['type']=='node' and m['ref'] in stops and m.get('role','').startswith('stop'):
            pt=(m['lon'],m['lat']);n=min(nodes,key=lambda q:(q[0]-pt[0])**2+(q[1]-pt[1])**2)
            if hav(n,pt)<300 and (not seq or seq[-1]!=n):seq.append(n);sn.append(m['ref'])
    path=[]
    for a,b in zip(seq,seq[1:]):
        try:seg=nx.shortest_path(G,a,b,weight='weight')
        except nx.NetworkXNoPath:continue
        path+=seg if not path else seg[1:]
    return path,sn
def pieces(p):
    segs=[[]]
    for q in p:
        if inb(q):segs[-1].append(q)
        elif segs[-1]:segs.append([])
    segs=[x for x in segs if len(x)>1]
    return max(segs,key=len) if segs else []
def nm(n):t=stops[n]['tags'];return t.get('name:en') or t.get('name')
ways={};routes=[];seen=set()
for rel in rels:
    t=rel['tags'];ln=line_of(t)
    if not ln or '급행' in t.get('name','') or '셔틀' in t.get('name','') or '직통' in t.get('name',''):continue
    for m in rel['members']:
        if m['type']=='way' and 'geometry' in m:
            g=[[round(p['lon'],4),round(p['lat'],4)] for p in m['geometry']]
            if sum(inb(p) for p in g)>=len(g)/2:ways.setdefault(ln,{})[m['ref']]=g
    p,_=route_path(rel);p=pieces(p)
    if len(p)<5:continue
    cum=[0]
    for a,b in zip(p,p[1:]):cum.append(cum[-1]+hav(a,b))
    st=[]
    for m in rel['members']:
        if m['type']=='node' and m['ref'] in stops and 'name' in stops[m['ref']].get('tags',{}):
            pt=(m['lon'],m['lat']);i=min(range(len(p)),key=lambda j:hav(p[j],pt))
            if hav(p[i],pt)<250:st.append([nm(m['ref']),round(cum[i])])
    st.sort(key=lambda s:s[1])
    routes.append({'ways':{m['ref'] for m in rel['members'] if m['type']=='way'},'line':ln,'name':t['name'],'from':nm(rel['members'][0]['ref']) if False else '', 'len':round(cum[-1]),'p':[[round(x,4),round(y,4)] for x,y in p],'cum':[round(c) for c in cum],'stops':st})
mx={}
for r in routes:mx[r['line']]=max(mx.get(r['line'],0),r['len'])
routes=[r for r in routes if r['len']>=0.3*mx[r['line']]]
routes.sort(key=lambda r:-r['len']);keep=[];cov={}
for r in routes:
    c=cov.setdefault(r['line'],set());new=len(r['ways']-c)/max(1,len(r['ways']))
    if new>=0.15:keep.append(r);c|=r['ways']
routes=keep
for r in routes:
    del r['ways']
    r['to']=r['stops'][-1][0] if r['stops'] else '';r['fr']=r['stops'][0][0] if r['stops'] else ''
    r['name']=r['name'].split(': ')[-1]
st={}
for rel in rels:
    ln=line_of(rel['tags'])
    if not ln:continue
    for m in rel['members']:
        if m['type']=='node' and m['ref'] in stops and 'name' in stops[m['ref']].get('tags',{}) and inb((m['lon'],m['lat'])):
            n=nm(m['ref']);s=st.setdefault(n,{'n':n,'x':0,'y':0,'c':0,'l':set()})
            s['x']+=m['lon'];s['y']+=m['lat'];s['c']+=1;s['l'].add(ln)
stations=[{'n':s['n'],'ll':[round(s['x']/s['c'],4),round(s['y']/s['c'],4)],'l':sorted(s['l'])} for s in st.values()]
rv=[[[round(p['lon'],4),round(p['lat'],4)] for p in w['geometry']] for w in river]
used={r['line'] for r in routes}
out={'lines':[{'n':k,'c':v,'ways':list(ways.get(k,{}).values())} for k,v in LINES if k in used],'routes':routes,'stations':stations,'thames':rv}
json.dump(out,open('data/network.json','w',encoding='utf-8'),separators=(',',':'),ensure_ascii=False)
print(os.path.getsize('data/network.json')//1024,'KB',len(routes),'routes',len(stations),'stations')
for r in routes:print(r['line'],r['len'],len(r['stops']),r['fr'],'->',r['to'])
