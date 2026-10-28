import requests, json, time, sys
MIRRORS=["https://overpass-api.de/api/interpreter","https://overpass.kumi.systems/api/interpreter","https://overpass.private.coffee/api/interpreter"]
def q(s,name):
    for i in range(6):
        m=MIRRORS[i%3]
        try:
            r=requests.post(m,data={"data":s},headers={"User-Agent":"bigbend-blindspots/1.0 (mapping challenge)"},timeout=180)
            if r.status_code==200:
                json.dump(r.json(),open(f"data/{name}.json","w",encoding="utf-8")); print(name,len(r.content)); return
            print(m,r.status_code)
        except Exception as e: print(m,e)
        time.sleep(8)
B="28.85,-103.80,29.80,-102.75"
q('[out:json][timeout:120];rel["boundary"="national_park"]["name"="Big Bend National Park"];out geom;',"park")
q(f'[out:json][timeout:150];way["highway"]({B});out geom;',"roads")
q(f'[out:json][timeout:120];(node["man_made"~"tower|mast"]({B});node["communication:mobile_phone"]({B});node["tower:type"="communication"]({B});way["man_made"~"tower|mast"]({B}););out center;',"towers")
q(f'[out:json][timeout:120];(node["natural"~"peak|spring|saddle"]["name"]({B});node["tourism"~"camp_site|viewpoint"]["name"]({B});node["amenity"~"ranger_station|shelter"]({B}););out;',"poi")
