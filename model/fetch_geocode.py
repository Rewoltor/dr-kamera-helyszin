import json,time,requests,pandas as pd,os,re,sys
UA={'User-Agent':'dr-screening-site-planner/0.1 (research prototype)','Accept-Language':'hu'}
cache_f='geocache.json'
cache=json.load(open(cache_f)) if os.path.exists(cache_f) else {}
def q(params):
    k=json.dumps(params,sort_keys=True,ensure_ascii=False)
    if k in cache: return cache[k]
    for attempt in range(3):
        try:
            r=requests.get('https://nominatim.openstreetmap.org/search',params={**params,'format':'jsonv2','limit':1,'countrycodes':'hu','addressdetails':0},headers=UA,timeout=30)
            if r.status_code==200:
                j=r.json(); cache[k]=j[0] if j else None; break
            time.sleep(5)
        except Exception as e:
            time.sleep(5)
    time.sleep(1.1)
    json.dump(cache,open(cache_f,'w'),ensure_ascii=False)
    return cache.get(k)
age=json.load(open('pest_age.json'))
out={'settlements':{},'sites':{}}
for code,nm in age['name'].items():
    r=q({'city':nm,'county':'Pest'}) or q({'q':f'{nm}, Pest vármegye'})
    out['settlements'][code]=r and {'lat':float(r['lat']),'lon':float(r['lon']),'disp':r.get('display_name')}
print('settlements done',sum(1 for v in out['settlements'].values() if v),flush=True)
p=pd.read_pickle('pest_prac.pkl')
sites=p.drop_duplicates('addr_key')[['addr_key','telepules','cim','irsz']]
for _,s in sites.iterrows():
    street=re.sub(r'\s+',' ',str(s.cim)).strip()
    street=re.sub(r'\bu\.\s*',' utca ',street); street=re.sub(r'\bkrt\.',' körút ',street); street=re.sub(r'\bltp\.?',' lakótelep',street)
    street=re.sub(r'\s+',' ',street).strip()
    # move house number to front for nominatim structured: "12 Fő utca" works either way; keep as is
    r=q({'street':street,'city':s.telepules,'postalcode':str(s.irsz)}) 
    lvl='address'
    if not r:
        r=q({'q':f'{s.cim}, {s.irsz} {s.telepules}'}); lvl='address-q'
    if not r: lvl='settlement'
    out['sites'][s.addr_key]=r and {'lat':float(r['lat']),'lon':float(r['lon']),'disp':r.get('display_name'),'type':r.get('type'),'cls':r.get('category') or r.get('class'),'level':lvl}
    json.dump(out,open('geo_out.json','w'),ensure_ascii=False)
print('sites done',sum(1 for v in out['sites'].values() if v),'of',len(sites),flush=True)
