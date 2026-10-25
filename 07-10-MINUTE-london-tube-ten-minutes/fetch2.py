import requests,json,time
H={'User-Agent':'mapping-challenge/1.0'}
def q(s):
    r=requests.post('https://overpass-api.de/api/interpreter',data={'data':s},headers=H,timeout=200);r.raise_for_status();return r.json()
d=q('[out:json][timeout:120];rel["route"="subway"]["network"="London Underground"];node(r:"stop");out;')
json.dump(d,open('data/stops.json','w'));print(len(d['elements']))
time.sleep(15)
t=q('[out:json][timeout:120];way["waterway"="river"]["name"="River Thames"](51.35,-0.7,51.7,0.35);out geom;')
json.dump(t,open('data/thames.json','w'));print(len(t['elements']))
