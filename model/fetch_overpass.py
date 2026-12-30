import requests,json,time
UA={'User-Agent':'dr-screening-site-planner/0.1 (research prototype)'}
EP='https://overpass-api.de/api/interpreter'
def run(name,q):
    for i in range(3):
        r=requests.post(EP,data={'data':q},headers=UA,timeout=400)
        if r.status_code==200:
            json.dump(r.json(),open(name,'w')); print(name,len(r.content),flush=True); return
        print(name,'status',r.status_code,r.text[:200],flush=True); time.sleep(30)
run('osm_settlements.json','''[out:json][timeout:300];
area["name"="Pest vármegye"]["admin_level"="6"]->.p;
rel(area.p)["boundary"="administrative"]["admin_level"="8"];
out geom;''')
run('osm_counties.json','''[out:json][timeout:300];
(rel["boundary"="administrative"]["admin_level"="6"]["name"="Pest vármegye"];
 rel["boundary"="administrative"]["name"="Budapest"]["admin_level"~"^(4|6)$"];);
out geom;''')
run('osm_rivers_roads.json','''[out:json][timeout:300];
(way["waterway"="river"]["name"~"^(Duna|Dunaág|Ráckevei-Duna|Szentendrei-Duna|Soroksári-Duna|Ráckevei \\\\(Soroksári\\\\)-Duna)$"](46.9,18.6,47.95,20.2);
 way["highway"="motorway"](46.9,18.6,47.95,20.2););
out geom;''')
