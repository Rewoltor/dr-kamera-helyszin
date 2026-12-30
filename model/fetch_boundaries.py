"""Settlement boundary polygons for the map, via Nominatim /lookup (OSM relation ids from the geocode cache).

Writes data/osm_settlement_polygons.geojson  (one feature per KSH settlement code)
"""
import json, time
from pathlib import Path
import requests

DATA = Path(__file__).resolve().parent.parent / "data"
UA = {"User-Agent": "dr-screening-site-planner/0.1 (research prototype)", "Accept-Language": "hu"}


def main():
    cache = json.load(open(DATA / "geocode_cache.json"))
    age = json.load(open(DATA / "ksh_census2022_pest_age.json"))
    code_by_name = {v: k for k, v in age["name"].items()}
    rel = {}
    for k, v in cache.items():
        q = json.loads(k)
        if v and "street" not in q and "postalcode" not in q and q.get("city") in code_by_name and v.get("osm_type") == "relation":
            rel.setdefault(code_by_name[q["city"]], v["osm_id"])
    codes = sorted(rel)
    feats = []
    for i in range(0, len(codes), 40):
        chunk = codes[i:i + 40]
        r = requests.get("https://nominatim.openstreetmap.org/lookup",
                         params={"osm_ids": ",".join(f"R{rel[c]}" for c in chunk), "format": "geojson",
                                 "polygon_geojson": 1, "polygon_threshold": 0.0004},
                         headers=UA, timeout=120)
        r.raise_for_status()
        by_id = {f["properties"]["osm_id"]: f for f in r.json()["features"]}
        for c in chunk:
            f = by_id.get(rel[c])
            if f:
                feats.append({"type": "Feature", "properties": {"code": c, "name": age["name"][c]}, "geometry": f["geometry"]})
        print(f"{min(i + 40, len(codes))}/{len(codes)}", flush=True)
        time.sleep(1.5)
    json.dump({"type": "FeatureCollection", "features": feats}, open(DATA / "osm_settlement_polygons.geojson", "w"))
    print("features", len(feats))


if __name__ == "__main__":
    main()
