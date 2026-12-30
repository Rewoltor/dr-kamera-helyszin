"""Pack map layers + model results into output/viz_data.json for the map and flow pages."""
import json
import math
import random
from collections import defaultdict
from pathlib import Path

from shapely.geometry import LineString, MultiPolygon, Point, Polygon, mapping, shape
from shapely.geometry.polygon import orient
from shapely.ops import linemerge, unary_union

ROOT = Path(__file__).resolve().parent.parent
DATA, OUT = ROOT / "data", ROOT / "output"
R = json.load(open(OUT / "model_results.json"))
P = R["params"]
rng = random.Random(7)


def cw(geom):
    """d3-geo wants clockwise exterior rings (opposite of RFC 7946)."""
    if isinstance(geom, Polygon):
        return orient(geom, sign=-1.0)
    if isinstance(geom, MultiPolygon):
        return MultiPolygon([orient(p, sign=-1.0) for p in geom.geoms])
    return geom


def km2(geom):
    return geom.area * 111.32 ** 2 * math.cos(math.radians(geom.centroid.y))


def rnd(geom, nd=4):
    def fix(c):
        if isinstance(c[0], (int, float)):
            return [round(c[0], nd), round(c[1], nd)]
        return [fix(x) for x in c]
    g = mapping(cw(geom))
    return {"type": g["type"], "coordinates": fix(g["coordinates"])}


def sample_inside(geom, n):
    """n random points inside a polygon, used as patients' home locations in the flow animation."""
    minx, miny, maxx, maxy = geom.bounds
    pts, tries = [], 0
    while len(pts) < n and tries < n * 60:
        tries += 1
        p = Point(rng.uniform(minx, maxx), rng.uniform(miny, maxy))
        if geom.contains(p):
            pts.append([round(p.x, 4), round(p.y, 4)])
    return pts


# ------------------------------------------------------------------ geometry
polys = {f["properties"]["code"]: shape(f["geometry"]).buffer(0)
         for f in json.load(open(DATA / "osm_settlement_polygons.geojson"))["features"]}
county = unary_union(list(polys.values())).buffer(0.0005).buffer(-0.0005)
dpolys = {f["properties"]["code"]: shape(f["geometry"]).buffer(0)
          for f in json.load(open(DATA / "osm_budapest_districts.geojson"))["features"]}
bp = unary_union(list(dpolys.values())).buffer(0.0004).buffer(-0.0004)
region = unary_union([county, bp]).buffer(0.0005).buffer(-0.0005)

rivers, roads = [], []
for el in json.load(open(DATA / "osm_rivers_roads.json"))["elements"]:
    if el.get("type") != "way" or not el.get("geometry"):
        continue
    ls = LineString([(p["lon"], p["lat"]) for p in el["geometry"]])
    (rivers if el.get("tags", {}).get("waterway") == "river" else roads).append(ls)
frame = region.envelope.buffer(0.05)
riv = linemerge(unary_union(rivers)).simplify(0.001).intersection(frame)
rd = linemerge(unary_union(roads)).simplify(0.0012).intersection(frame)

# ------------------------------------------------------------------ lookups
tm = json.load(open(DATA / "travel_minutes.json"))
tix = {k: i for i, k in enumerate(tm["ids"])}
T = lambda a, b: tm["min"][tix[a]][tix[b]]
site = {s["id"]: s for s in R["sites"]}
spec = {s["id"]: s for s in R["specialist_sites"]}
cam_stats = {c["id"]: c for c in R["camera_stats"]}
units = {u["id"]: u for u in R["demand_units"]}
gp_sel, spec_sel = set(R["gp_selected"]), set(R["spec_selected"])
role = {}
for sl in R["slots"]:
    role[sl["primary"]] = ("primary", sl["slot"], 0)
    for i, b in enumerate(sl["backups"], 1):
        role[b["id"]] = ("backup", sl["slot"], i)
used_ids = set(gp_sel) | {b["id"] for sl in R["slots"] for b in sl["backups"]}
short_bp = lambda name: name.replace("Budapest ", "").replace(" kerület", " ker.")

# ------------------------------------------------------------------ Sankey + histogram inputs per region
oc = P["outcomes"]
ocs = sum(oc.values())
sankey = {}
for reg in ("all", "Budapest", "Pest"):
    U = [u for u in R["demand_units"] if reg in ("all", u["region"])]
    ids = {u["id"] for u in U}
    fl = [f for f in R["flows"] if f["from"] in ids]
    tier = defaultdict(float)
    for f in fl:
        tier["gp" if f["to"] in gp_sel else "spec"] += f["attended"]
    cross = sum(f["attended"] for f in fl if (site.get(f["to"]) or spec.get(f["to"]))["region"] != units[f["from"]]["region"])
    sankey[reg] = {
        "diabetics": round(sum(u["diabetics"] for u in U)), "eligible": round(sum(u["eligible"] for u in U)),
        "participating": round(sum(u["participating"] for u in U)),
        "gp": round(tier["gp"]), "spec": round(tier["spec"]), "cross_border": round(cross),
    }

# ------------------------------------------------------------------ pack
out = {
    "kpi": R["kpi"], "params": {k: v for k, v in P.items() if k != "weights"}, "weights": P["weights"],
    "region": rnd(region.simplify(0.0008)), "county": rnd(county.simplify(0.0008)), "budapest": rnd(bp.simplify(0.0006)),
    "rivers": rnd(riv, 3), "motorways": rnd(rd, 3),
    "areas": [{
        "code": s["code"], "name": s["name"], "region": "Pest", "jaras": s["jaras"].replace(" járás", ""), "pop": s["pop"],
        "dm": s["diabetics"], "lat": round(s["lat"], 4), "lon": round(s["lon"], 4), "tmin": s["minutes_to_nearest"],
        "near": s["nearest_pilot_site"], "att": s["attended_in_pilot"],
        "km2": round(km2(polys[s["code"]]), 1) if s["code"] in polys else None,
        "geom": rnd(polys[s["code"]].simplify(0.0006)) if s["code"] in polys else None,
        "pts": sample_inside(polys[s["code"]], 12) if s["code"] in polys else [],
    } for s in R["settlements"]] + [{
        "code": d["code"], "name": short_bp(d["name"]), "region": "Budapest", "jaras": "Budapest", "pop": d["pop"],
        "dm": d["diabetics"], "lat": round(d["lat"], 4), "lon": round(d["lon"], 4), "tmin": d["minutes_to_nearest"],
        "near": d["nearest_pilot_site"], "att": d["attended_in_pilot"],
        "km2": round(km2(dpolys[d["code"]]), 1) if d["code"] in dpolys else None,
        "geom": rnd(dpolys[d["code"]].simplify(0.0003)) if d["code"] in dpolys else None, "pts": [],
    } for d in R["bp_districts"]],
    "units": [{
        "id": u["id"], "r": u["region"][0], "area": u["area"], "lat": round(u["lat"], 5), "lon": round(u["lon"], 5),
        "dm": round(u["diabetics"]), "att": u["attended"],
    } for u in R["demand_units"]],
    "gp": [{
        "id": s["id"], "region": s["region"], "name": short_bp(s["settlement"]) if s["region"] == "Budapest" else s["settlement"],
        "addr": s["address"], "lat": round(s["lat"], 5), "lon": round(s["lon"], 5),
        "score": round(s["score"], 1), "rank": s["score_rank"], "p": s["p_accept"], "n": s["n_active"], "vac": s["n_vacant"],
        "dm15": s["demand_raw"], "docs": s["doctors"][:6] if s["id"] in used_ids else [],
        "role": role.get(s["id"], ("candidate", 0, 0))[0], "slot": role.get(s["id"], (0, 0, 0))[1], "b": role.get(s["id"], (0, 0, 0))[2],
        "pilot": bool(s["flag_pilot"]), "dmc": bool(s["flag_dm"]), "eye": bool(s["flag_eye"]), "att": R["attended_by_site"].get(s["id"], 0),
    } for s in R["sites"]],
    "spec": [{
        "id": s["id"], "region": s["region"], "name": s["name"],
        "town": short_bp(s["settlement"]) if s["region"] == "Budapest" else s["settlement"],
        "addr": s["address"], "lat": round(s["lat"], 5), "lon": round(s["lon"], 5),
        "dm": s["diabetology"], "eye": s["ophthalmology"], "sel": s["id"] in spec_sel, "att": R["attended_by_site"].get(s["id"], 0),
    } for s in R["specialist_sites"]],
    "se": R["se_clinic"],
    "slots": [{"slot": sl["slot"], "region": sl["region"], "primary": sl["primary"], "fill": sl["fill_probability"],
               "backups": [{"id": b["id"], "rec": b["recovery_pct"], "min": b["minutes_from_primary"]} for b in sl["backups"]]}
              for sl in R["slots"]],
    "cams": [{**c, "name": (short_bp(site[c["id"]]["settlement"]) if c["id"] in site and site[c["id"]]["region"] == "Budapest"
                            else site[c["id"]]["settlement"]) if c["id"] in site else
                           (short_bp(spec[c["id"]]["settlement"]) if spec[c["id"]]["region"] == "Budapest" else spec[c["id"]]["settlement"])}
             for c in R["camera_stats"]],
    "flows": [{"f": f["from"], "t": f["to"], "a": round(f["attended"], 1), "m": round(f["minutes"], 1)}
              for f in R["flows"] if f["attended"] >= 1],
    "se_minutes": {f: round(T(f, "SE_EYE"), 1) for f in R["gp_selected"] + R["spec_selected"]},
    "referral": R["referral"],
    "sankey": sankey,
}
json.dump(out, open(OUT / "viz_data.json", "w"), ensure_ascii=False, separators=(",", ":"))
tot_a = sum(f["attended"] for f in R["flows"])
kept = sum(f["a"] for f in out["flows"])
print("viz_data.json", round((OUT / "viz_data.json").stat().st_size / 1024), "KB | flows", len(out["flows"]),
      f"(keeps {100 * kept / tot_a:.1f}% of screened) | areas", len(out["areas"]), "| units", len(out["units"]))
print("sankey", json.dumps(sankey))
