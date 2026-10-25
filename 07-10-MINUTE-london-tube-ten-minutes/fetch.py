import requests,json
q='[out:json][timeout:120];rel["route"="subway"]["network"="London Underground"];out geom;'
r=requests.post('https://overpass-api.de/api/interpreter',data={'data':q},headers={'User-Agent':'mapping-challenge/1.0'},timeout=180)
r.raise_for_status();d=r.json()
json.dump(d,open('data/raw.json','w'))
print(len(d['elements']))
for e in d['elements'][:80]:
    t=e['tags'];print(t.get('name'),'|',t.get('colour'),'|',t.get('ref'),'|',len(e['members']))
