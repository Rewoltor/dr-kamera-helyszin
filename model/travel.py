"""Driving-time matrix between all model points (demand units + facilities) via the public OSRM router.

Input : data/points.json   [{id, lat, lon}, ...]
Output: data/travel_minutes.json  {"ids": [...], "min": [[...]], "km": [[...]]}
Re-uses any pairs already in an existing travel_minutes.json, so adding points only queries the new blocks.
"""
import json, sys, time
from pathlib import Path
import requests

DATA = Path(__file__).resolve().parent.parent / "data"
UA = {"User-Agent": "dr-screening-site-planner/0.1 (research prototype)"}
CHUNK = 50  # 50 sources + 50 destinations = 100 coordinates per request (demo server limit)


def table(src, dst):
    coords = ";".join(f"{p['lon']:.6f},{p['lat']:.6f}" for p in src + dst)
    s = ";".join(str(i) for i in range(len(src)))
    d = ";".join(str(i) for i in range(len(src), len(src) + len(dst)))
    url = (f"https://router.project-osrm.org/table/v1/driving/{coords}"
           f"?sources={s}&destinations={d}&annotations=duration,distance")
    for attempt in range(6):
        try:
            r = requests.get(url, headers=UA, timeout=60)
            if r.status_code == 200 and r.json().get("code") == "Ok":
                j = r.json()
                return j["durations"], j["distances"]
        except Exception as e:  # network hiccup
            print("retry", e, file=sys.stderr)
        time.sleep(3 + attempt * 4)
    raise RuntimeError("OSRM failed")


def main():
    pts = json.load(open(DATA / "points.json"))
    n = len(pts)
    old = {}
    f = DATA / "travel_minutes.json"
    if f.exists():
        o = json.load(open(f))
        oi = {k: i for i, k in enumerate(o["ids"])}
        old = {"ix": oi, "min": o["min"], "km": o["km"]}
    # keep coordinates consistent with the old run: a point that moved is treated as new
    prev_pts = {p["id"]: p for p in json.load(open(DATA / "points_prev.json"))} if (DATA / "points_prev.json").exists() else {}
    known = {p["id"] for p in pts if old and p["id"] in old["ix"]
             and (not prev_pts or (p["id"] in prev_pts and abs(prev_pts[p["id"]]["lat"] - p["lat"]) < 1e-6
                                   and abs(prev_pts[p["id"]]["lon"] - p["lon"]) < 1e-6))}
    pts = sorted(pts, key=lambda p: (p["id"] not in known, p["id"]))
    mins = [[None] * n for _ in range(n)]
    kms = [[None] * n for _ in range(n)]
    asked = 0
    for i in range(0, n, CHUNK):
        for j in range(0, n, CHUNK):
            A, B = pts[i:i + CHUNK], pts[j:j + CHUNK]
            if all(p["id"] in known for p in A + B):
                for a, pa in enumerate(A):
                    for b, pb in enumerate(B):
                        mins[i + a][j + b] = old["min"][old["ix"][pa["id"]]][old["ix"][pb["id"]]]
                        kms[i + a][j + b] = old["km"][old["ix"][pa["id"]]][old["ix"][pb["id"]]]
                continue
            dur, dist = table(A, B)
            asked += 1
            for a, row in enumerate(dur):
                for b, v in enumerate(row):
                    mins[i + a][j + b] = None if v is None else round(v / 60, 2)
                    kms[i + a][j + b] = None if dist[a][b] is None else round(dist[a][b] / 1000, 2)
            time.sleep(1.0)
        print(f"rows {i}-{min(i + CHUNK, n)} of {n} | OSRM requests so far {asked}", flush=True)
    json.dump({"ids": [p["id"] for p in pts], "min": mins, "km": kms}, open(f, "w"))
    json.dump(pts, open(DATA / "points_prev.json", "w"))


if __name__ == "__main__":
    main()
