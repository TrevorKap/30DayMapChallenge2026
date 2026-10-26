import requests,json,time
H={'User-Agent':'mapping-challenge/1.0'}
def q(s):
    for i in range(6):
        for u in ('https://overpass-api.de/api/interpreter','https://overpass.kumi.systems/api/interpreter'):
            try:
                r=requests.post(u,data={'data':s},headers=H,timeout=250);r.raise_for_status();return r.json()
            except Exception as e:print(u,e);time.sleep(10)
    raise SystemExit('overpass down')
B='(37.25,126.6,37.9,127.4)'
d=q(f'[out:json][timeout:200];rel["route"="subway"]{B};out geom;')
json.dump(d,open('data/raw.json','w',encoding='utf-8'),ensure_ascii=False);print(len(d['elements']))
