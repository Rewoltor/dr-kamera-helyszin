"""Build the model inputs: settlements (demand), GP practices, GP sites and specialist sites (supply).

Reads raw public data from ../data and writes ../data/model_inputs.json and ../data/points.json.
"""
import json, math, re, time, unicodedata
from collections import defaultdict
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

# ---------------------------------------------------------------- assumptions
# Relative diabetes prevalence by 10-year age band. Shape follows the Hungarian pattern
# (≈20% among 50+, Tóth et al., BJO 2017; ≈10% of adults, Tóth et al. BJO 2016); the
# absolute level is calibrated so the county total matches the plan document's estimate.
AGE_PREV = {"Y_LT10": 0.002, "Y10-19": 0.004, "Y20-29": 0.008, "Y30-39": 0.02, "Y40-49": 0.05,
            "Y50-59": 0.11, "Y60-69": 0.19, "Y70-79": 0.24, "Y80-89": 0.22, "Y_GE90": 0.18}
PEST_DIABETICS_TOTAL = 165_000      # plan doc: ~165k diabetics in Pest county (pop. share of 1.2M)
ADULT_BANDS = ["Y20-29", "Y30-39", "Y40-49", "Y50-59", "Y60-69", "Y70-79", "Y80-89", "Y_GE90"]
# Known engagement signals (from the context documents; editable in the Excel later)
PILOT_EXPERIENCE = {"130091102": "DIGI4Care DR pilot site (MedProFam, Páty) – Tomey camera already used here"}
PRAXISKOZOSSEG_HINTS = {  # settlement -> note
    "Szentendre": "Practice community active (Hetedhét PK per plan doc; Doktor HÁ Kft. consortium lead per OKFŐ filing)",
    "Budakalász": "Practice community active (Hetedhét PK per plan doc)",
    "Vecsés": "Practice consortium (Vecsési Háziorvosi Kft. lead provider per OKFŐ filing)",
}
SE_CLINIC = {"id": "SE_EYE", "name": "Semmelweis Egyetem Szemészeti Klinika (Reading Center)",
             "address": "1085 Budapest, Mária utca 39.", "lat": 47.48766, "lon": 19.06934}

UA = {"User-Agent": "dr-screening-site-planner/0.1 (research prototype)", "Accept-Language": "hu"}
GEO_CACHE = DATA / "geocode_cache.json"
_cache = json.load(open(GEO_CACHE)) if GEO_CACHE.exists() else {}


def geocode(params):
    k = json.dumps(params, sort_keys=True, ensure_ascii=False)
    if k in _cache:
        return _cache[k]
    r = requests.get("https://nominatim.openstreetmap.org/search",
                     params={**params, "format": "jsonv2", "limit": 1, "countrycodes": "hu"},
                     headers=UA, timeout=30)
    j = r.json() if r.status_code == 200 else []
    _cache[k] = j[0] if j else None
    json.dump(_cache, open(GEO_CACHE, "w"), ensure_ascii=False)
    time.sleep(1.1)
    return _cache[k]


def street_for_geocoder(cim):
    s = re.sub(r"\s+", " ", str(cim)).strip()
    s = re.sub(r"\bu\.\s*", " utca ", s)
    s = re.sub(r"\bkrt\.", " körút ", s)
    s = re.sub(r"\bltp\.?", " lakótelep", s)
    return re.sub(r"\s+", " ", s).strip()


ABBREV = [(r"József A\.?", "József Attila"), (r"Kossuth L\.?", "Kossuth Lajos"), (r"Dózsa Gy\.?", "Dózsa György"),
          (r"Bajcsy[- ]Zs\.?", "Bajcsy-Zsilinszky"), (r"Móricz Zs\.?", "Móricz Zsigmond"), (r"\bSzt\.\s*", "Szent "),
          (r"Petőfi S\.?", "Petőfi Sándor"), (r"Táncsics M\.?", "Táncsics Mihály"), (r"Deák F\.?", "Deák Ferenc"),
          (r"Balass[ai] B(\.|álint)?", "Balassi Bálint"), (r"Balassa u", "Balassi Bálint u"),
          (r"Szent-Györgyi A\.?", "Szent-Györgyi Albert"), (r"Bacsó B\.?", "Bacsó Béla"), (r"Páter K\.?", "Páter Kis Szaniszló"),
          (r"Dr\. Lengyel L\.?", "Lengyel Lajos"), (r"Blaháné út\.", "Blaháné út"), (r"Rákóczi Ferenc", "Rákóczi")]


def expand_abbrev(cim):
    s = str(cim)
    for a, b in ABBREV:
        s = re.sub(a, b, s)
    s = re.sub(r"(\d+)\s*/?\s*[a-zA-Z]?\b.*$", r"\1", s)  # drop building / floor / door suffixes
    return street_for_geocoder(s)


def geocode_harder(cim, city, irsz):
    """Fallbacks for addresses the first pass missed: expanded abbreviations, then street centre."""
    full = expand_abbrev(cim)
    g = geocode({"street": full, "city": city, "postalcode": str(irsz)}) or geocode({"q": f"{full}, {city}"})
    if g:
        return {"lat": float(g["lat"]), "lon": float(g["lon"]), "level": "address-expanded"}
    street = re.sub(r"\s*\d.*$", "", full).strip()
    g = street and geocode({"street": street, "city": city})
    if g:
        return {"lat": float(g["lat"]), "lon": float(g["lon"]), "level": "street"}
    return None


def strip_acc(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def addr_key(settlement, cim):
    """settlement | street stem | first house number  (merges 'u.'/'utca', '6' vs '6-8', floor notes)."""
    s = strip_acc(str(cim).lower())
    s = re.sub(r"(\d+)\s*\.?\s*(emelet|em\.|fsz|foldszint|b\s*ep|ep\.).*$", r"\1", s)
    m = re.search(r"\d+", s)
    num = m.group(0) if m else ""
    stem = s[: m.start()] if m else s
    stem = re.sub(r"\b(utca|u|ut|uti|ter|krt|korut|koz|setany|sor|park|lakotelep|ltp|fotér|foter|tere)\b\.?", " ", stem)
    stem = re.sub(r"[^a-z]", "", stem)
    return f"{settlement}|{stem}|{num}"


def legacy_key(settlement, cim):
    """Key used by the geocoding pass (data/geo_out.json)."""
    s = str(cim).lower().strip()
    s = re.sub(r"\butca\b", "u.", s)
    s = s.replace(" u ", " u. ").replace("  ", " ")
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[\s\.]+$", "", s)
    s = s.replace("ltp", "ltp.").replace("..", ".")
    return str(settlement).strip() + "|" + s


def hav(a, b):
    R = 6371.0
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV", "XVI", "XVII",
         "XVIII", "XIX", "XX", "XXI", "XXII", "XXIII"]


def bp_key(irsz, cim):
    """Budapest address key: postcode | street stem | first house number."""
    k = addr_key("", cim).split("|")
    return f"BP|{str(irsz).strip()}|{k[1]}|{k[2]}"


def closed_host(name):
    """Institutions whose outpatient units serve a closed or specialty population (national specialty institutes,
    police counter-terrorism service): not suitable public screening hosts or referral clinics."""
    s = str(name)
    return bool(re.search(r"Terrorelhárítás", s)) or ("Országos" in s and "Intézet" in s and "Centrumkórház" not in s)


def is_child_unit(name):
    return bool(re.search(r"gyermek|gyerek|pediátr|Heim Pál|csecsem", str(name), re.I))


def build_budapest(k, jaro_all):
    """Budapest districts (demand) + GP sites and diabetology / eye sites (supply)."""
    age = json.load(open(DATA / "ksh_census2022_budapest_age.json"))
    geo = json.load(open(DATA / "budapest_geo.json"))
    polys = {f["properties"]["code"]: f for f in json.load(open(DATA / "osm_budapest_districts.geojson"))["features"]}
    hnt = pd.read_excel(DATA / "ksh_helysegnevtar_2025.xlsx", sheet_name=0, header=2, dtype=str)
    hnt["code"] = hnt["Helység KSH kódja"].str.zfill(5)
    hnt = hnt.set_index("code")
    from shapely.geometry import shape
    bands = defaultdict(dict)
    for r in age["rows"]:
        bands[r["TERUL_GEO5"]][r["TEL_SZ_ADAT"]] = int(r["OBS_VALUE"] or 0)
    districts = []
    for code, b in bands.items():
        pop22 = sum(b.values())
        pop25 = int(hnt.loc[code, "Lakó-népesség"])
        scale = pop25 / pop22
        c = shape(polys[code]["geometry"]).representative_point() if code in polys else None
        districts.append({
            "code": code, "name": f"Budapest {ROMAN[int(age['name'][code].split()[1].rstrip('.')) - 1]}. kerület",
            "short": f"{ROMAN[int(age['name'][code].split()[1].rstrip('.')) - 1]}.", "region": "Budapest",
            "jaras": "Budapest", "status": "főváros", "jaras_seat": True, "pop": pop25,
            "adults": round(sum(b.get(x, 0) for x in ADULT_BANDS) * scale),
            "pop65": round((b.get("Y60-69", 0) * 0.5 + sum(b.get(x, 0) for x in ["Y70-79", "Y80-89", "Y_GE90"])) * scale),
            "diabetics": round(sum(b.get(x, 0) * pr for x, pr in AGE_PREV.items()) * scale * k),
            "lat": c.y if c else None, "lon": c.x if c else None,
        })
    for d_ in districts:
        d_["dm_rate"] = d_["diabetics"] / d_["pop"]
    dist_by = {d_["code"]: d_ for d_ in districts}

    df = pd.read_excel(DATA / "neak_haziorvosi_szolgalatok.xlsx", header=0, dtype=str)
    df.columns = ["megye", "hsz", "tipus", "forma", "neak", "szolgaltato", "irsz", "telepules", "cim", "tel",
                  "ellatando", "jaras", "orvos"]
    p = df[df.megye.str.contains("BUDAPEST", na=False) & df.tipus.isin(["F", "V"])].copy().reset_index(drop=True)
    p["vacant"] = p.orvos.str.strip().str.upper().eq("BETÖLTETLEN")
    p["served"] = p.ellatando.fillna("").map(lambda x: [c for c in re.findall(r"\d{5}", x) if c in dist_by])
    n_serving = defaultdict(int)
    for codes in p.served:
        for c in codes:
            n_serving[c] += 1
    p["est_adults"] = p.served.map(lambda cs: sum(dist_by[c]["adults"] / n_serving[c] for c in cs))
    p["est_diabetics"] = p.served.map(lambda cs: sum(dist_by[c]["diabetics"] / n_serving[c] for c in cs))
    p["key"] = [bp_key(i, c) for i, c in zip(p.irsz, p.cim)]
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            x = parent[x]
        return x

    pts = {}
    for i, r in p.iterrows():
        pts[i] = geo["gp"].get(f"{r.irsz}|{r.cim}")
        parent[find(i)] = find(r.key)
    idx = list(p.index)
    for a in idx:
        for b in idx:
            if a < b and pts[a] and pts[b] and pts[a]["level"].startswith("address") and pts[b]["level"].startswith("address") \
                    and hav((pts[a]["lat"], pts[a]["lon"]), (pts[b]["lat"], pts[b]["lon"])) < 0.04:
                parent[find(a)] = find(b)
    groups = defaultdict(list)
    for i in idx:
        groups[find(i)].append(i)

    j = jaro_all[(jaro_all.megye == "20") & jaro_all.t_irsz.str.strip().str.startswith("1")].copy()
    j["key"] = [bp_key(i, c) for i, c in zip(j.t_irsz, j.t_cim)]
    adult = ~(j.rendelo.map(is_child_unit) | j.intezmeny.map(is_child_unit)) & ~j.intezmeny.map(closed_host)
    gest = j.rendelo.str.contains("terhességi", case=False, na=False)
    is_dm = (j.szakma.str.contains("diabet", case=False, na=False) | j.rendelo.str.contains("diab", case=False, na=False)) & adult & ~gest
    is_eye = j.szakmakod.str.startswith("07", na=False) & adult
    dm_keys, eye_keys = set(j.key[is_dm]), set(j.key[is_eye])

    sites = []
    for n, (root, members) in enumerate(sorted(groups.items(), key=lambda kv: (p.irsz[kv[1][0]], p.cim[kv[1][0]]))):
        m = p.loc[members]
        first = m.iloc[0]
        g = next((pts[i] for i in members if pts[i]), None)
        dcode = next((c for cs in m.served for c in cs), None)
        if not g:
            g = {"lat": dist_by[dcode]["lat"], "lon": dist_by[dcode]["lon"], "level": "district"}
        keys = set(m.key)
        sites.append({
            "id": f"BGP{n + 1:03d}", "region": "Budapest", "settlement": first.telepules.strip(), "settlement_code": dcode,
            "jaras": first.jaras.strip(), "address": f"{first.irsz} Budapest, {first.cim.strip()}",
            "lat": g["lat"], "lon": g["lon"], "geo_level": g["level"],
            "n_practices": len(m), "n_active": int((~m.vacant).sum()), "n_vacant": int(m.vacant.sum()),
            "doctors": [d for d in m.orvos.str.strip() if d.upper() != "BETÖLTETLEN"],
            "providers": sorted(set(m.szolgaltato.str.strip())), "phones": sorted(set(m.tel.dropna().str.strip())),
            "hsz": list(m.hsz), "est_adults": round(m.est_adults.sum()), "est_diabetics_on_list": round(m.est_diabetics.sum()),
            "served_settlements": sorted({c for cs in m.served for c in cs}),
            "colocated_diabetology": bool(keys & dm_keys), "colocated_ophthalmology": bool(keys & eye_keys),
            "pilot_experience": "", "practice_community": "",
            "multi_practice_provider": bool(m.szolgaltato.str.contains("Háziorvosi|Egészségügyi|Egészségház|Rendelő|Szakrendel", case=False).any()),
        })
    p["site_id"] = None
    for x in sites:
        p.loc[p.hsz.isin(x["hsz"]), "site_id"] = x["id"]

    spec = []
    for key, grp in j[is_dm | is_eye].groupby("key"):
        f = grp.iloc[0]
        g = geo["jaro"].get(f"{f.t_irsz}|{f.t_cim}")
        if not g:
            continue
        dnum = int(str(f.t_irsz).strip()[1:3])
        spec.append({"id": f"BSP{len(spec) + 1:02d}", "region": "Budapest", "name": f.intezmeny.strip(),
                     "settlement": f"Budapest {ROMAN[dnum - 1]}. kerület",
                     "address": f"{f.t_irsz} Budapest, {f.t_cim.strip()}", "lat": g["lat"], "lon": g["lon"],
                     "diabetology": bool(is_dm[grp.index].any()), "ophthalmology": bool(is_eye[grp.index].any()),
                     "phone": f.tel, "units": sorted(set(grp.rendelo.str.strip()))})
    print(f"Budapest: districts {len(districts)} | practices {len(p)} | GP sites {len(sites)} | "
          f"diabetology {sum(x['diabetology'] for x in spec)} | eye {sum(x['ophthalmology'] for x in spec)} | "
          f"diabetics {sum(d_['diabetics'] for d_ in districts):,}")
    return districts, sites, spec, p


def main():
    # ---------------------------------------------------------- settlements
    age = json.load(open(DATA / "ksh_census2022_pest_age.json"))
    bands = defaultdict(dict)
    for r in age["rows"]:
        bands[r["TERUL_GEO5"]][r["TEL_SZ_ADAT"]] = int(r["OBS_VALUE"] or 0)
    hnt = pd.read_excel(DATA / "ksh_helysegnevtar_2025.xlsx", sheet_name=0, header=2, dtype=str)
    hnt = hnt[hnt["Vármegye megnevezése"] == "Pest"].copy()
    hnt["code"] = hnt["Helység KSH kódja"].str.zfill(5)
    hnt = hnt.set_index("code")
    geo = json.load(open(DATA / "geo_out.json"))

    settlements = []
    for code, b in bands.items():
        pop22 = sum(b.values())
        h = hnt.loc[code] if code in hnt.index else None
        pop25 = int(h["Lakó-népesség"]) if h is not None else pop22
        scale = pop25 / pop22 if pop22 else 1
        g = geo["settlements"].get(code)
        settlements.append({
            "code": code, "name": age["name"][code], "jaras": age["jaras"][code],
            "status": h["Helység jogállása"] if h is not None else "",
            "jaras_seat": bool(h is not None and h["Járás székhelye"] == age["name"][code]),
            "pop": pop25,
            "adults": round(sum(b.get(k, 0) for k in ADULT_BANDS) * scale),
            "pop65": round((b.get("Y60-69", 0) * 0.5 + sum(b.get(k, 0) for k in ["Y70-79", "Y80-89", "Y_GE90"])) * scale),
            "raw_dm": sum(b.get(k, 0) * p for k, p in AGE_PREV.items()) * scale,
            "lat": g["lat"], "lon": g["lon"],
        })
    k = PEST_DIABETICS_TOTAL / sum(s["raw_dm"] for s in settlements)
    for s in settlements:
        s["diabetics"] = round(s.pop("raw_dm") * k)
        s["dm_rate"] = s["diabetics"] / s["pop"] if s["pop"] else 0
    print("calibration factor", round(k, 3), "| adult prevalence",
          round(sum(s["diabetics"] for s in settlements) / sum(s["adults"] for s in settlements), 3))
    sett_by_code = {s["code"]: s for s in settlements}

    # ---------------------------------------------------------- GP practices
    df = pd.read_excel(DATA / "neak_haziorvosi_szolgalatok.xlsx", header=0, dtype=str)
    df.columns = ["megye", "hsz", "tipus", "forma", "neak", "szolgaltato", "irsz", "telepules", "cim", "tel",
                  "ellatando", "jaras", "orvos"]
    p = df[(df.megye == "PEST") & (df.tipus.isin(["F", "V"]))].copy()
    p["vacant"] = p.orvos.str.strip().str.upper().eq("BETÖLTETLEN")
    p["served"] = p.ellatando.fillna("").map(lambda s: [c for c in re.findall(r"\d{5}", s) if c in sett_by_code])
    # equal split of each settlement's adults / diabetics among the adult practices serving it
    n_serving = defaultdict(int)
    for codes in p.served:
        for c in codes:
            n_serving[c] += 1
    p["est_adults"] = p.served.map(lambda cs: sum(sett_by_code[c]["adults"] / n_serving[c] for c in cs))
    p["est_diabetics"] = p.served.map(lambda cs: sum(sett_by_code[c]["diabetics"] / n_serving[c] for c in cs))
    p["key"] = [addr_key(t, c) for t, c in zip(p.telepules, p.cim)]

    # ---------------------------------------------------------- GP sites (merge same building)
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            x = parent[x]
        return x

    def union(a, b):
        parent[find(a)] = find(b)

    p = p.reset_index(drop=True)
    pts = {}
    for i, r in p.iterrows():
        g = geo["sites"].get(legacy_key(r.telepules, r.cim))
        if g is None:
            g = geocode({"street": street_for_geocoder(r.cim), "city": r.telepules, "postalcode": str(r.irsz)}) or None
            g = g and {"lat": float(g["lat"]), "lon": float(g["lon"]), "level": "address"}
        if g is None:
            g = geocode_harder(r.cim, r.telepules, r.irsz)
        pts[i] = g
        union(i, r.key)
    # fuzzy same-building merge: same settlement + house number, street names share the first 6 letters
    # (e.g. Monor 'Balassa B. u. 23' / 'Balassi B. u. 23' / 'Balassa u. 23')
    by_num = defaultdict(list)
    for i, key in zip(p.index, p.key):
        t, stem, num = key.split("|")
        if num and len(stem) >= 6:
            by_num[(t, num, stem[:6])].append(i)
    for members in by_num.values():
        for b in members[1:]:
            union(members[0], b)
    # proximity merge (same settlement, address-level hits within 40 m)
    idx = list(p.index)
    for a in idx:
        for b in idx:
            if a < b and p.telepules[a] == p.telepules[b] and pts[a] and pts[b] \
                    and pts[a].get("level", "address").startswith("address") and pts[b].get("level", "address").startswith("address") \
                    and hav((pts[a]["lat"], pts[a]["lon"]), (pts[b]["lat"], pts[b]["lon"])) < 0.04:
                union(a, b)
    groups = defaultdict(list)
    for i in idx:
        groups[find(i)].append(i)

    jaro = pd.read_excel(DATA / "neak_jarobeteg_intezmenyek.xlsx", header=1, dtype=str)
    jaro.columns = ["megye", "megye_nev", "neak", "intezmeny", "sz_irsz", "sz_varos", "sz_cim", "tel", "rendelo_id",
                    "rendelo", "szakmakod", "szakma", "t_irsz", "t_varos", "t_cim"]
    jaro_all = jaro.copy()
    jaro = jaro[jaro.megye == "12"].copy()
    jaro["key"] = [addr_key(t, c) for t, c in zip(jaro.t_varos, jaro.t_cim)]
    adult = ~(jaro.rendelo.map(is_child_unit) | jaro.intezmeny.map(is_child_unit)) & ~jaro.intezmeny.map(closed_host)
    gest = jaro.rendelo.str.contains("terhességi", case=False, na=False)
    is_dm = (jaro.szakma.str.contains("diabet", case=False, na=False) | jaro.rendelo.str.contains("diab", case=False, na=False)) & adult & ~gest
    is_eye = jaro.szakmakod.str.startswith("07", na=False) & adult
    dm_keys, eye_keys = set(jaro.key[is_dm]), set(jaro.key[is_eye])

    sites = []
    for n, (root, members) in enumerate(sorted(groups.items(), key=lambda kv: (p.telepules[kv[1][0]], p.cim[kv[1][0]]))):
        m = p.loc[members]
        first = m.iloc[0]
        g = next((pts[i] for i in members if pts[i]), None)
        sc = sett_by_code.get(next((c for cs in m.served for c in cs if sett_by_code[c]["name"] == first.telepules), None) or "", None)
        sc = sc or next((s for s in settlements if s["name"] == first.telepules), None)
        level = (g or {}).get("level", "address") if g else "settlement"
        if not g:
            g = {"lat": sc["lat"], "lon": sc["lon"]}
        keys = set(m.key)
        hsz_list = list(m.hsz)
        sites.append({
            "id": f"GP{n + 1:03d}", "region": "Pest", "settlement": first.telepules, "settlement_code": sc["code"] if sc else None,
            "jaras": first.jaras, "address": f"{first.irsz} {first.telepules}, {first.cim}",
            "lat": g["lat"], "lon": g["lon"], "geo_level": level,
            "n_practices": len(m), "n_active": int((~m.vacant).sum()), "n_vacant": int(m.vacant.sum()),
            "doctors": [d for d in m.orvos.str.strip() if d.upper() != "BETÖLTETLEN"],
            "providers": sorted(set(m.szolgaltato.str.strip())), "phones": sorted(set(m.tel.dropna().str.strip())),
            "hsz": hsz_list,
            "est_adults": round(m.est_adults.sum()), "est_diabetics_on_list": round(m.est_diabetics.sum()),
            "served_settlements": sorted({c for cs in m.served for c in cs}),
            "colocated_diabetology": bool(keys & dm_keys), "colocated_ophthalmology": bool(keys & eye_keys),
            "pilot_experience": "; ".join(PILOT_EXPERIENCE[h] for h in hsz_list if h in PILOT_EXPERIENCE),
            "practice_community": PRAXISKOZOSSEG_HINTS.get(first.telepules, ""),
            "multi_practice_provider": bool(m.szolgaltato.str.contains("Háziorvosi|Egészségügyi|Egészségház|Rendelő", case=False).any()),
        })
    p["site_id"] = None
    for s in sites:
        p.loc[p.hsz.isin(s["hsz"]), "site_id"] = s["id"]

    # ---------------------------------------------------------- specialist sites
    spec = []
    for key, grp in jaro.groupby("key"):
        dm = bool(is_dm[grp.index].any())
        eye = bool(is_eye[grp.index].any())
        if not (dm or eye):
            continue
        f = grp.iloc[0]
        g = geocode({"street": street_for_geocoder(f.t_cim), "city": f.t_varos, "postalcode": str(f.t_irsz)}) \
            or geocode({"q": f"{f.t_cim}, {f.t_irsz} {f.t_varos}"})
        sc = next((s for s in settlements if s["name"] == f.t_varos), None)
        lat, lon = (float(g["lat"]), float(g["lon"])) if g else (sc["lat"], sc["lon"])
        spec.append({"id": f"SP{len(spec) + 1:02d}", "region": "Pest", "name": f.intezmeny.strip(), "settlement": f.t_varos,
                     "address": f"{f.t_irsz} {f.t_varos}, {f.t_cim}", "lat": lat, "lon": lon,
                     "diabetology": dm, "ophthalmology": eye, "phone": f.tel,
                     "units": sorted(set(grp.rendelo[is_dm[grp.index] | is_eye[grp.index]].str.strip()))})

    for s_ in settlements:
        s_["region"] = "Pest"
    districts, bsites, bspec, bp = build_budapest(k, jaro_all)
    sites += bsites
    spec += bspec
    p["region"] = "Pest"
    bp["region"] = "Budapest"
    allp = pd.concat([p, bp], ignore_index=True)
    out = {"settlements": settlements, "bp_districts": districts, "sites": sites, "specialist_sites": spec, "se_clinic": SE_CLINIC,
           "practices": allp.drop(columns=["served"]).assign(served=allp.served).to_dict(orient="records"),
           "calibration_factor": k}
    json.dump(out, open(DATA / "model_inputs.json", "w"), ensure_ascii=False, default=str)
    points = ([{"id": s["code"], "lat": s["lat"], "lon": s["lon"]} for s in settlements]
              + [{"id": s["id"], "lat": s["lat"], "lon": s["lon"]} for s in sites]
              + [{"id": s["id"], "lat": s["lat"], "lon": s["lon"]} for s in spec]
              + [{"id": SE_CLINIC["id"], "lat": SE_CLINIC["lat"], "lon": SE_CLINIC["lon"]}])
    json.dump(points, open(DATA / "points.json", "w"))
    print(f"settlements {len(settlements)} | practices {len(p)} | GP sites {len(sites)} | specialist sites {len(spec)}")
    print("site geocode levels", pd.Series([s['geo_level'] for s in sites]).value_counts().to_dict())


if __name__ == "__main__":
    main()
