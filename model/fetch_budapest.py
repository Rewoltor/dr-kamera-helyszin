"""Budapest inputs: census age bands per district, geocoded GP / diabetology / eye-clinic addresses,
district boundary polygons. Uses the shared Nominatim cache in data/geocode_cache.json.

Writes data/ksh_census2022_budapest_age.json, data/budapest_geo.json, data/osm_budapest_districts.geojson
"""
import json, re, sys, time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prep  # noqa: E402  (geocode cache + address helpers)

DATA = prep.DATA
UA = prep.UA
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV", "XVI", "XVII",
         "XVIII", "XIX", "XX", "XXI", "XXII", "XXIII"]


def bp_street(cim):
    s = re.sub(r"\s+", " ", str(cim)).strip()
    s = re.sub(r"(?i)\bu\.\s*", " utca ", s)
    s = re.sub(r"(?i)\bkrt\.\s*", " körút ", s)
    s = re.sub(r"(?i)\bltp\.?", " lakótelep", s)
    s = re.sub(r"(?i)\bsgt\.?", " sugárút", s)
    s = re.sub(r"(\d+)\s*[/\-]?\s*[a-zA-Z]?\b.*$", r"\1", s)  # drop building / floor / door suffixes
    return re.sub(r"\s+", " ", s).strip()


# NEAK spellings that OSM cannot match (typos, abbreviated first names, wrong street type)
FIX = {
    "KRISZTINA U. 37/A.": "Krisztina körút 37", "RÓBERT K. KRT. 44.": "Róbert Károly körút 44",
    "Róbert Károly krt 44.": "Róbert Károly körút 44", "Erzsébet Kirkályné útja 47.": "Erzsébet királyné útja 47",
    "Sósmocsár utca 1-3.": "Sósmocsár utca 1", "SÓSMOCSÁR UTCA 1-3.": "Sósmocsár utca 1", "ADY ENRDE UTCA 122.": "Ady Endre utca 122",
    "NAGYSÁNDOR J.U.72. CSENGŐ U.TCA 3.": "Nagysándor József utca 72", "HENGERMALOM UTCA 14.": "Hengermalom út 14",
    "LISZT F. UTCA 23/A": "Liszt Ferenc utca 23", "TÁNCSICS M. U. 104.": "Táncsics Mihály utca 104",
    "JÓZSEF KÖRÚT36.": "József körút 36", "KOSSUTH L. U. 95.": "Kossuth Lajos utca 95", "UGOCSA ÚT 6/B.": "Ugocsa utca 6",
    "RÁCZ ALADÁR U. 5.": "Rácz Aladár út 5", "CSATARKA UTCA 51.": "Csatárka út 51", "CSATÁRKA UTCA 51.": "Csatárka út 51",
    "CENTENÁRIUMI SÉTÁNY 24.": "Centenáriumi sétány 24", "BAJAKI F. U. 1-3.": "Bajáki Ferenc utca 1",
    "DOLGOZÓ UTCA 12.": "Dolgozó utca 12", "CZIFRA GYÖRGY UTCA 53.": "Czifra György utca 53",
}


def geocode_bp(cim, irsz):
    street = FIX.get(str(cim).strip()) or bp_street(cim)
    for params, level in (({"street": street, "city": "Budapest", "postalcode": str(irsz)}, "address"),
                          ({"street": prep.expand_abbrev(street), "city": "Budapest"}, "address-expanded"),
                          ({"q": f"{street}, {irsz} Budapest"}, "address-q"),
                          ({"street": re.sub(r"\s*\d.*$", "", street), "city": "Budapest", "postalcode": str(irsz)}, "street"),
                          ({"postalcode": str(irsz), "city": "Budapest"}, "postcode")):
        g = prep.geocode(params)
        if g:
            return {"lat": float(g["lat"]), "lon": float(g["lon"]), "level": level}
    return None


def main():
    # ---- census
    hnt = pd.read_excel(DATA / "ksh_helysegnevtar_2025.xlsx", sheet_name=0, header=2, dtype=str)
    d = hnt[hnt["Helység megnevezése"].str.match(r"Budapest \d\d\. ker\.", na=False)].copy()
    d["code"] = d["Helység KSH kódja"].str.zfill(5)
    names = dict(zip(d.code, d["Helység megnevezése"]))
    ages = "Y_LT10+Y10-19+Y20-29+Y30-39+Y40-49+Y50-59+Y60-69+Y70-79+Y80-89+Y_GE90"
    url = (f"https://nepszamlalas2022.ksh.hu/api/dataflows/WBS003/V67/d/TIME_PERIOD:2022,"
           f"TERUL_GEO5:{'+'.join(sorted(names))},TEL_SZ_ADAT:{ages}")
    rows = requests.get(url, headers=UA, timeout=90).json()
    json.dump({"rows": rows, "name": names, "jaras": {c: "Budapest" for c in names}},
              open(DATA / "ksh_census2022_budapest_age.json", "w"), ensure_ascii=False)
    print("census rows", len(rows), flush=True)

    # ---- district boundaries
    rel = {}
    for code, nm in names.items():
        k = int(nm.split()[1].rstrip("."))
        g = prep.geocode({"q": f"Budapest {ROMAN[k - 1]}. kerület"})
        if not (g and g.get("osm_type") == "relation"):
            g = prep.geocode({"q": f"{ROMAN[k - 1]}. kerület, Budapest"})
        if g and g.get("osm_type") == "relation":
            rel[code] = g["osm_id"]
    feats = []
    codes = sorted(rel)
    for i in range(0, len(codes), 40):
        chunk = codes[i:i + 40]
        r = requests.get("https://nominatim.openstreetmap.org/lookup",
                         params={"osm_ids": ",".join(f"R{rel[c]}" for c in chunk), "format": "geojson",
                                 "polygon_geojson": 1, "polygon_threshold": 0.0002}, headers=UA, timeout=120)
        by_id = {f["properties"]["osm_id"]: f for f in r.json()["features"]}
        for c in chunk:
            if rel[c] in by_id:
                feats.append({"type": "Feature", "properties": {"code": c, "name": names[c]}, "geometry": by_id[rel[c]]["geometry"]})
        time.sleep(1.5)
    json.dump({"type": "FeatureCollection", "features": feats}, open(DATA / "osm_budapest_districts.geojson", "w"))
    print("district polygons", len(feats), flush=True)

    # ---- addresses
    out = {"gp": {}, "jaro": {}}
    df = pd.read_excel(DATA / "neak_haziorvosi_szolgalatok.xlsx", header=0, dtype=str)
    df.columns = ["megye", "hsz", "tipus", "forma", "neak", "szolgaltato", "irsz", "telepules", "cim", "tel", "ellatando", "jaras", "orvos"]
    bp = df[df.megye.str.contains("BUDAPEST", na=False) & df.tipus.isin(["F", "V"])].drop_duplicates(["irsz", "cim"])
    for n, r in enumerate(bp.itertuples()):
        out["gp"][f"{r.irsz}|{r.cim}"] = geocode_bp(r.cim, r.irsz)
        if n % 25 == 0:
            print("gp", n, len(bp), flush=True)
            json.dump(out, open(DATA / "budapest_geo.json", "w"), ensure_ascii=False)
    j = pd.read_excel(DATA / "neak_jarobeteg_intezmenyek.xlsx", header=1, dtype=str)
    j.columns = ["megye", "megye_nev", "neak", "intezmeny", "sz_irsz", "sz_varos", "sz_cim", "tel", "rendelo_id", "rendelo",
                 "szakmakod", "szakma", "t_irsz", "t_varos", "t_cim"]
    j = j[(j.megye == "20") & j.t_irsz.str.strip().str.startswith("1")]  # code 20 also holds national institutions outside Budapest
    keep = j.szakma.str.contains("diabet", case=False, na=False) | j.rendelo.str.contains("diab", case=False, na=False) \
        | j.szakmakod.str.startswith("07", na=False)
    for r in j[keep].drop_duplicates(["t_irsz", "t_cim"]).itertuples():
        out["jaro"][f"{r.t_irsz}|{r.t_cim}"] = geocode_bp(r.t_cim, r.t_irsz)
    json.dump(out, open(DATA / "budapest_geo.json", "w"), ensure_ascii=False)
    print("done gp", sum(1 for v in out["gp"].values() if v), "/", len(out["gp"]),
          "jaro", sum(1 for v in out["jaro"].values() if v), "/", len(out["jaro"]), flush=True)


if __name__ == "__main__":
    main()
