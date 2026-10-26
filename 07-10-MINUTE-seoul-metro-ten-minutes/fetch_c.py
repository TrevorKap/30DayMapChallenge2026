import json,time
exec(open('fetch.py',encoding='utf-8').read().split("B=")[0])
ids=set()
for f in ('raw','raw2'):
    for e in json.load(open(f'data/{f}.json',encoding='utf-8'))['elements']:ids.add(e['id'])
L=','.join(map(str,sorted(ids)))
d=q(f'[out:json][timeout:250];rel(id:{L});node(r:"stop");out;')
json.dump(d,open('data/stops.json','w',encoding='utf-8'),ensure_ascii=False);print(len(d['elements']))
time.sleep(10)
h=q('[out:json][timeout:120];way["waterway"="river"]["name"="한강"](37.35,126.6,37.75,127.4);out geom;')
json.dump(h,open('data/river.json','w',encoding='utf-8'),ensure_ascii=False);print(len(h['elements']))
