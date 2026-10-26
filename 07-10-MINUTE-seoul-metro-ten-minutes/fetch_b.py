import json,time,collections
exec(open('fetch.py',encoding='utf-8').read().split("B=")[0])
B='(37.25,126.6,37.9,127.4)'
d=q(f'[out:json][timeout:200];rel["route"~"^(light_rail|train|subway)$"]["name"~"분당선|신분당|공항철도|경의|경춘|중앙선|우이|신림|김포|의정부|용인|에버라인|인천 도시철도 2|GTX|경강|서해|신안산|수인"]{B};out geom;')
json.dump(d,open('data/raw2.json','w',encoding='utf-8'),ensure_ascii=False)
for e in d['elements']:
    t=e['tags'];print(t.get('route'),t.get('network'),t.get('ref'),t.get('colour'),t.get('name'),sum(m['type']=='way' for m in e['members']))
