"""Budapest + Pest county DR-screening pilot: score GP sites, pick the 20-camera network, rank backups,
simulate refusals, and model where patients actually come from.

Reads ../data/model_inputs.json + ../data/travel_minutes.json (+ optional edits in the workbook),
writes ../output/model_results.json
"""
import json, re, math, os, random
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA, OUT = ROOT / "data", ROOT / "output"

PARAMS = {
    "k_gp": 10,                 # slide 28: 10 GP cameras ...
    "k_spec": 10,               # ... + 10 diabetology / outpatient cameras, for Budapest + Pest together (slide 29)
    "regions": ["Budapest", "Pest"],
    "uptake": 0.60,             # plan doc: 60% participation assumption
    "capacity": 3500,           # screenings / camera / year (15 min/exam, ~3 screening days a week, 46 weeks)
    "t_free": 10,               # minutes: no travel penalty up to this drive time
    "half_life": 15,            # participation halves for every further 15 minutes of driving
    "huff_gamma": 4,            # how strongly patients prefer the nearest / best camera when several are in reach
    "catch_t": 15,              # minutes: catchment used for the demand score
    "access_t": 30,             # minutes: catchment used for the access score
    "backup_radius": 20,        # minutes between a primary and its backups (same region)
    "n_backups": 3,
    "max_per_settlement": 1,    # one camera per settlement / Budapest district (both tiers together)
    "min_gap": 3,               # minutes: no two cameras in the same building / next door
    "beta_access": float(os.environ.get("BETA", 0.5)),  # weight of travel-weighted access for ALL eligible diabetics
    # penalty per eligible diabetic a camera's nearest-camera catchment is off its region's fair share (népességarányos).
    # Budapest: everyone is within ~15 min of several sites, so even load per camera is what matters.
    # Pest: distance is the barrier, so the access term spreads the cameras instead (balancing there pulls them into the agglomeration).
    "balance": {"Budapest": float(os.environ.get("BALANCE_BP", 0.2)), "Pest": float(os.environ.get("BALANCE_PEST", 0.0))},
    "spec_eye_bonus": 0.10,     # diabetology sites with an eye clinic on site: referrals stay in the building
    "weights": {"demand": 0.30, "access": 0.20, "size": 0.20, "physician": 0.15, "readiness": 0.15},
    "outcomes": {"negative": 0.684, "positive": 0.143, "ungradable": 0.174},  # DIGI4Care HU close-out sheet
    "severe_share_of_positive": 0.30,  # share of positives sent straight to the SE clinic
    "accept_base": 0.25, "accept_span": 0.50,
    "sims": 20000, "seed": 42,
    # manual decisions that override the optimiser: chosen site -> site the team picked instead
    "replace": {"BGP063": "BGP054"},  # VII. Hevesi Sándor tér 1. -> VI. Eötvös utca 4. (team decision, 2026-11-18)
}


CLOSED_GP = re.compile(r"\bBRFK\b|\bORFK\b|Terrorelhárítás|\bTEK\b|^NAV$|Rendőr|Honvéd|Büntetés-végrehajt", re.I)


def w_travel(t, P=PARAMS):
    if t is None:
        return 0.0
    return 1.0 if t <= P["t_free"] else 0.5 ** ((t - P["t_free"]) / P["half_life"])


def hamilton(total, weights):
    keys = list(weights)
    s = sum(weights.values())
    raw = {k: total * weights[k] / s for k in keys}
    out = {k: int(math.floor(raw[k])) for k in keys}
    for k in sorted(keys, key=lambda k: -(raw[k] - out[k]))[: total - sum(out.values())]:
        out[k] += 1
    return out


def read_overrides():
    """Physician ages and readiness flags typed into the workbook's 'GP sites' sheets (columns M-R)."""
    wbp = OUT / "Pest_DR_pilot_sites.xlsx"
    if not wbp.exists():
        return {}
    from openpyxl import load_workbook
    wb = load_workbook(wbp, read_only=True)
    ov = {}
    for name in wb.sheetnames:
        if name.startswith("GP sites"):
            for row in wb[name].iter_rows(min_row=2, values_only=True):
                if row and row[0]:
                    ov[row[0]] = dict(zip(["age", "dm", "eye", "pilot", "pk", "org"], row[12:18]))
    return ov


def main():
    P = PARAMS
    ov = read_overrides()
    inp = json.load(open(DATA / "model_inputs.json"))
    tm = json.load(open(DATA / "travel_minutes.json"))
    ix = {k: i for i, k in enumerate(tm["ids"])}
    M = tm["min"]

    def T(a, b):
        return M[ix[a]][ix[b]]

    # ------------------------------------------------------------- demand units
    # Pest: settlements. Budapest: GP practice sites (patients are registered with a practice near home),
    # each carrying its share of the district's diabetics.
    dem = []
    for s in inp["settlements"]:
        dem.append({"id": s["code"], "region": "Pest", "name": s["name"], "area": s["code"], "diabetics": s["diabetics"],
                    "lat": s["lat"], "lon": s["lon"]})
    for x in inp["sites"]:
        if x["region"] == "Budapest" and x["est_diabetics_on_list"] > 0:
            dem.append({"id": x["id"], "region": "Budapest", "name": x["settlement"], "area": x["settlement_code"],
                        "diabetics": x["est_diabetics_on_list"], "lat": x["lat"], "lon": x["lon"]})
    for d in dem:
        d["eligible"] = d["diabetics"] * P["uptake"]
    dem_by = {d["id"]: d for d in dem}
    dm_by_region = defaultdict(float)
    for d in dem:
        dm_by_region[d["region"]] += d["diabetics"]

    # GP practices run for one institution's own staff (police HQ, counter-terrorism, tax authority) are
    # not open to the public, so they cannot host a camera. Their patients still count as demand.
    closed_gp = lambda x: all(CLOSED_GP.search(p_) for p_ in x["providers"])
    sites = [x for x in inp["sites"] if x["n_active"] > 0 and not closed_gp(x)]
    spec = [x for x in inp["specialist_sites"] if x["diabetology"]]
    eye = [x for x in inp["specialist_sites"] if x["ophthalmology"]]

    # ------------------------------------------------------------- site score (normalised within region)
    for x in sites:
        times = [(d, T(d["id"], x["id"])) for d in dem]
        x["demand_raw"] = round(sum(d["diabetics"] for d, t in times if t is not None and t <= P["catch_t"]))
        acc = [(d["diabetics"], t) for d, t in times if t is not None and t <= P["access_t"]]
        x["mean_travel_raw"] = round(sum(a * t for a, t in acc) / max(1, sum(a for a, _ in acc)), 1)
        if x["region"] == "Budapest":
            x["hub"] = 0.8  # every Budapest district is on the metro / tram / bus network
        else:
            home = next((s for s in inp["settlements"] if s["code"] == x["settlement_code"]), None)
            x["hub"] = 1.0 if home and home["jaras_seat"] else (0.6 if home and home["status"] == "város" else 0.3)
        o = ov.get(x["id"], {})
        flag = lambda key, default: int(o[key]) if o.get(key) in (0, 1) else int(default)
        x["physician_age"] = float(o["age"]) if isinstance(o.get("age"), (int, float)) else None
        x["flag_dm"] = flag("dm", x["colocated_diabetology"])
        x["flag_eye"] = flag("eye", x["colocated_ophthalmology"])
        x["flag_pilot"] = flag("pilot", bool(x["pilot_experience"]))
        x["flag_pk"] = flag("pk", bool(x["practice_community"]))
        x["flag_org"] = flag("org", x["multi_practice_provider"])
        x["flag_vacancy"] = int(x["n_vacant"] > 0)
    W = P["weights"]
    for reg in P["regions"]:
        rs = [x for x in sites if x["region"] == reg]
        lo_d = math.log(max(1, min(x["demand_raw"] for x in rs)))
        hi_d = math.log(max(x["demand_raw"] for x in rs))
        lo_a, hi_a = min(x["est_adults"] for x in rs), max(x["est_adults"] for x in rs)
        for x in rs:
            c = {}
            c["demand"] = (math.log(max(1, x["demand_raw"])) - lo_d) / (hi_d - lo_d)
            c["access"] = 0.6 * max(0, 1 - x["mean_travel_raw"] / P["access_t"]) + 0.4 * x["hub"]
            c["size"] = 0.6 * min(1, math.log(x["n_active"]) / math.log(7)) + 0.4 * (x["est_adults"] - lo_a) / (hi_a - lo_a)
            c["physician"] = 0.5 if x["physician_age"] is None else max(0, min(1, (70 - x["physician_age"]) / 35))
            r = 0.3 + 0.25 * x["flag_dm"] + 0.15 * x["flag_eye"] + 0.30 * x["flag_pilot"] + 0.15 * x["flag_pk"] \
                + 0.10 * x["flag_org"] - 0.20 * x["flag_vacancy"]
            c["readiness"] = max(0, min(1, r))
            x["components"] = {k: round(v, 4) for k, v in c.items()}
            x["score"] = round(100 * sum(W[k] * c[k] for k in W), 2)
            x["p_accept"] = round(P["accept_base"] + P["accept_span"] * (0.5 * c["physician"] + 0.3 * c["readiness"] + 0.2 * c["size"]), 3)
            x["quality"] = 0.75 + 0.5 * x["score"] / 100
        rs.sort(key=lambda x: -x["score"])
        for i, x in enumerate(rs):
            x["score_rank"] = i + 1
    sites.sort(key=lambda x: (x["region"], x["score_rank"]))
    for x in spec:
        x["quality"] = 1.0 + P["spec_eye_bonus"] * bool(x["ophthalmology"])

    # ------------------------------------------------------------- allocation model (numpy)
    fac = {x["id"]: x for x in sites + spec}
    cand = [x["id"] for x in sites] + [x["id"] for x in spec]
    ci = {f: i for i, f in enumerate(cand)}
    E = np.array([d["eligible"] for d in dem])
    Wm = np.array([[w_travel(T(d["id"], f)) for f in cand] for d in dem])
    Q = np.array([fac[f]["quality"] for f in cand])
    Tm = np.array([[T(d["id"], f) if T(d["id"], f) is not None else 999.0 for f in cand] for d in dem])
    cap, gamma, beta = P["capacity"], P["huff_gamma"], P["beta_access"]
    fairE = np.zeros(len(cand))  # filled once the regional quotas are known
    cand_reg = [fac[f]["region"] for f in cand]
    reg_rows = {r: np.array([i for i, d in enumerate(dem) if d["region"] == r]) for r in P["regions"]}
    Tm_r = {r: Tm[rows] for r, rows in reg_rows.items()}
    E_r = {r: E[rows] for r, rows in reg_rows.items()}

    def allocate(sel, detail=False):
        """Patients choose among the selected cameras (Huff model: drive-time decay x site quality),
        participation set by the best option, then each camera rations to capacity."""
        k = [ci[f] for f in sel]
        Ws = Wm[:, k]
        best = Ws.max(1)
        part = E * best
        A = (Ws * Q[k]) ** gamma
        tot = A.sum(1)
        share = np.divide(A, tot[:, None], out=np.zeros_like(A), where=tot[:, None] > 0)
        load = (part[:, None] * share).sum(0)
        screened = np.minimum(load, cap)
        # népességarányos: within each region, each camera's nearest-camera catchment (that region's residents,
        # that region's cameras) should be close to the region's fair share
        imbalance = 0.0
        for reg, rows in reg_rows.items():
            kr = [c for c in k if cand_reg[c] == reg]
            if not kr or not P["balance"][reg]:
                continue
            catchE = np.bincount(Tm_r[reg][:, kr].argmin(1), weights=E_r[reg], minlength=len(kr))
            imbalance += P["balance"][reg] * np.abs(catchE - fairE[kr]).sum()
        obj = float((screened * Q[k]).sum() + beta * part.sum() - imbalance)
        if not detail:
            return obj
        r = np.divide(screened, load, out=np.zeros_like(load), where=load > 0)
        flows = part[:, None] * share * r[None, :]
        return obj, flows, load, screened, part

    # ------------------------------------------------------------- cameras per region (népességarányosan)
    quota = {}
    for tier, k in (("gp", P["k_gp"]), ("spec", P["k_spec"])):
        for reg, n in hamilton(k, {r: dm_by_region[r] for r in P["regions"]}).items():
            quota[(tier, reg)] = n
    groups = {(t, r): [x["id"] for x in (sites if t == "gp" else spec) if x["region"] == r] for (t, r) in quota}
    elig_by_region = defaultdict(float)
    for d in dem:
        elig_by_region[d["region"]] += d["eligible"]
    for f in cand:
        r = fac[f]["region"]
        fairE[ci[f]] = elig_by_region[r] / (quota[("gp", r)] + quota[("spec", r)])

    def allowed(sel, c):
        if c in sel:
            return False
        sc = fac[c].get("settlement")
        if sum(1 for f in sel if fac[f].get("settlement") == sc) >= P["max_per_settlement"]:
            return False
        return all((T(f, c) or 99) >= P["min_gap"] and (T(c, f) or 99) >= P["min_gap"] for f in sel)

    sel = {g: [] for g in quota}
    while any(len(sel[g]) < quota[g] for g in quota):
        cur = [f for g in sel for f in sel[g]]
        best = None
        for g in quota:
            if len(sel[g]) >= quota[g]:
                continue
            for c in groups[g]:
                if allowed(cur, c):
                    v = allocate(cur + [c])
                    if best is None or v > best[0]:
                        best = (v, g, c)
        sel[best[1]].append(best[2])
    improved = True
    while improved:
        improved = False
        cur_all = [f for g in sel for f in sel[g]]
        cur_val = allocate(cur_all)
        for g in quota:
            for i in range(len(sel[g])):
                rest = [f for f in cur_all if f != sel[g][i]]
                for c in groups[g]:
                    if allowed(rest, c):
                        v = allocate(rest + [c])
                        if v > cur_val + 1.0:  # at least one more patient-equivalent
                            sel[g][i] = c
                            improved = True
                            break
                if improved:
                    break
            if improved:
                break
    for g in sel:  # manual overrides keep the slot, swap the site
        sel[g] = [P["replace"].get(f, f) for f in sel[g]]
    gp_sel = [f for g in quota if g[0] == "gp" for f in sel[g]]
    spec_sel = [f for g in quota if g[0] == "spec" for f in sel[g]]
    final = gp_sel + spec_sel

    # ------------------------------------------------------------- backups per GP slot (same region)
    # Which offices make the list: recovered value x chance of accepting. Contact order: recovered value, highest first.
    # (Going down a list until someone accepts, E[A then B] - E[B then A] = pA * pB * (vA - vB), so value order is optimal.)
    used = set(gp_sel)
    slots = []
    full = allocate(final)
    order = sorted(gp_sel, key=lambda f: (P["regions"].index(fac[f]["region"]), -(full - allocate([g for g in final if g != f]))))
    for f in order:
        without = [g for g in final if g != f]
        v_without = allocate(without)
        primary_value = full - v_without
        cands = []
        for c in groups[("gp", fac[f]["region"])]:
            t = T(f, c)
            if c in used or t is None or t > P["backup_radius"] or not allowed(without, c):
                continue
            rec = allocate(without + [c]) - v_without
            cands.append((rec * fac[c]["p_accept"], rec, t, c))
        cands.sort(reverse=True)
        backups = []
        for ev, rec, t, c in sorted(cands[: P["n_backups"]], key=lambda x: -x[1]):
            used.add(c)
            backups.append({"id": c, "recovery_value": round(rec), "recovery_pct": round(100 * rec / primary_value, 1) if primary_value else 0,
                            "minutes_from_primary": round(t, 1), "p_accept": fac[c]["p_accept"]})
        slots.append({"slot": len(slots) + 1, "region": fac[f]["region"], "primary": f, "primary_value": round(primary_value), "backups": backups})
    reserve = [x["id"] for x in sites if x["id"] not in used][:30]

    # ------------------------------------------------------------- Monte Carlo: refusals + fall-back to backups
    rng = random.Random(P["seed"])
    fill = [0] * len(slots)
    which = [defaultdict(int) for _ in slots]
    obj_ratio = []
    n_sims = P["sims"]
    sample_every = max(1, n_sims // 400)
    for it in range(n_sims):
        chosen = []
        for k, sl in enumerate(slots):
            chain = [sl["primary"]] + [b["id"] for b in sl["backups"]]
            pick = next((c for c in chain if rng.random() < fac[c]["p_accept"]), None)
            if pick:
                fill[k] += 1
                which[k][pick] += 1
                chosen.append(pick)
        if it % sample_every == 0:
            obj_ratio.append(allocate(chosen + spec_sel) / full)
    no_backup_expected = sum(fac[s["primary"]]["p_accept"] for s in slots)
    for k, sl in enumerate(slots):
        sl["fill_probability"] = round(fill[k] / n_sims, 3)
        sl["primary_probability"] = round(which[k][sl["primary"]] / n_sims, 3)

    # ------------------------------------------------------------- flows, catchments, KPIs
    obj, flows, load, screened, part = allocate(final, detail=True)
    part_by = {d["id"]: float(part[i]) for i, d in enumerate(dem)}
    att_site = {f: float(screened[i]) for i, f in enumerate(final)}
    load_site = {f: float(load[i]) for i, f in enumerate(final)}
    flow_list = []
    for di, d in enumerate(dem):
        for fi, f in enumerate(final):
            a = flows[di, fi]
            if a >= 0.5:
                flow_list.append({"from": d["id"], "to": f, "attended": round(float(a), 1), "minutes": round(T(d["id"], f), 1)})
    nearest = {}
    for d in dem:
        nearest[d["id"]] = min((T(d["id"], f), f) for f in final if T(d["id"], f) is not None)
    catch = defaultdict(lambda: {"diabetics": 0.0, "eligible": 0.0, "units": 0})
    for d in dem:
        c = catch[nearest[d["id"]][1]]
        c["diabetics"] += d["diabetics"]
        c["eligible"] += d["eligible"]
        c["units"] += 1
    att_dem = defaultdict(float)
    for fl in flow_list:
        att_dem[fl["from"]] += fl["attended"]

    referral = {}
    for f in final:
        best = min(eye, key=lambda e: T(f, e["id"]) if T(f, e["id"]) is not None else 9e9)
        referral[f] = {"eye_clinic": best["id"], "minutes": T(f, best["id"]), "se_minutes": T(f, "SE_EYE")}

    def kpis(region=None):
        D = [d for d in dem if region in (None, d["region"])]
        tot = sum(d["diabetics"] for d in D)
        within = lambda m: round(100 * sum(d["diabetics"] for d in D if nearest[d["id"]][0] <= m) / tot, 1)
        fl = [x for x in flow_list if region in (None, dem_by[x["from"]]["region"])]
        att = sum(x["attended"] for x in fl)
        cams = [f for f in final if region in (None, fac[f]["region"])]
        return {
            "diabetics_total": round(tot), "eligible_total": round(tot * P["uptake"]),
            "cameras": len(cams), "gp_cameras": sum(1 for f in cams if f in gp_sel), "spec_cameras": sum(1 for f in cams if f in spec_sel),
            "participating": round(sum(part_by[d["id"]] for d in D)),
            "screenings_of_residents": round(att),
            "screenings_at_region_cameras": round(sum(att_site[f] for f in cams)),
            "screenings_gp": round(sum(att_site[f] for f in cams if f in gp_sel)),
            "screenings_spec": round(sum(att_site[f] for f in cams if f in spec_sel)),
            "capacity_total": P["capacity"] * len(cams),
            "pct_within_15": within(15), "pct_within_20": within(20), "pct_within_30": within(30),
            "mean_travel_screened": round(sum(x["attended"] * x["minutes"] for x in fl) / max(1, att), 1),
            "diabetics_per_camera": round(tot / max(1, len(cams))),
        }
    kpi = kpis()
    pest_jaras_with = {s["jaras"] for s in inp["settlements"]
                       if any(fac[f]["region"] == "Pest" and fac[f].get("settlement") == s["name"] for f in final)}
    kpi.update({
        "screenings_per_year": round(sum(att_site.values())),
        "expected_slots_filled_with_backups": round(sum(sl["fill_probability"] for sl in slots), 2),
        "expected_slots_filled_without_backups": round(no_backup_expected, 2),
        "expected_value_retained_pct": round(100 * sum(obj_ratio) / len(obj_ratio), 1),
        "outcomes": {k: round(sum(att_site.values()) * v) for k, v in P["outcomes"].items()},
        "by_region": {r: kpis(r) for r in P["regions"]},
        "quota": {f"{t}|{r}": n for (t, r), n in quota.items()},
        "pest_jarasok_with_site": len(pest_jaras_with),
        "pest_jarasok_without_site": sorted({s["jaras"] for s in inp["settlements"]} - pest_jaras_with),
    })

    sett_out = []
    for s in inp["settlements"]:
        t, f = nearest[s["code"]]
        sett_out.append({**s, "nearest_pilot_site": f, "minutes_to_nearest": round(t, 1),
                         "attended_in_pilot": round(att_dem[s["code"]])})
    bpd_out = []
    for d_ in inp["bp_districts"]:
        units = [d for d in dem if d["region"] == "Budapest" and d["area"] == d_["code"]]
        dm = sum(u["diabetics"] for u in units) or 1
        near_f = defaultdict(float)
        for u in units:
            near_f[nearest[u["id"]][1]] += u["diabetics"]
        bpd_out.append({**d_, "minutes_to_nearest": round(sum(u["diabetics"] * nearest[u["id"]][0] for u in units) / dm, 1),
                        "nearest_pilot_site": max(near_f, key=near_f.get) if near_f else None,
                        "attended_in_pilot": round(sum(att_dem[u["id"]] for u in units))})
    camera_stats = [{"id": f, "region": fac[f]["region"], "tier": "gp" if f in gp_sel else "spec",
                     "catchment_diabetics": round(catch[f]["diabetics"]), "catchment_eligible": round(catch[f]["eligible"]),
                     "demand_load": round(load_site[f]), "screened": round(att_site[f])} for f in final]

    res = {"params": P, "kpi": kpi, "gp_selected": gp_sel, "spec_selected": spec_sel, "slots": slots,
           "reserve": reserve, "referral": referral, "attended_by_site": {k: round(v) for k, v in att_site.items()},
           "camera_stats": camera_stats, "flows": flow_list,
           "demand_units": [{**d, "nearest": nearest[d["id"]][1], "minutes_to_nearest": round(nearest[d["id"]][0], 1),
                             "participating": round(part_by[d["id"]], 1), "attended": round(att_dem[d["id"]], 1)} for d in dem],
           "sites": sites, "specialist_sites": inp["specialist_sites"], "settlements": sett_out, "bp_districts": bpd_out,
           "se_clinic": inp["se_clinic"], "practices": inp["practices"]}
    OUT.mkdir(exist_ok=True)
    json.dump(res, open(OUT / "model_results.json", "w"), ensure_ascii=False, default=str)
    print(json.dumps({k: v for k, v in kpi.items() if k != "by_region"}, indent=1, ensure_ascii=False))
    for r in P["regions"]:
        print(r, json.dumps(kpi["by_region"][r], ensure_ascii=False))
    for sl in slots:
        x = fac[sl["primary"]]
        print(sl["slot"], x["region"], x["address"], "| score", x["score"], "| p", x["p_accept"], "| fill", sl["fill_probability"],
              "| backups:", ", ".join(fac[b["id"]]["address"] for b in sl["backups"]))
    print("SPEC:", [fac[f]["region"] + ": " + fac[f]["name"] + " / " + fac[f]["address"] for f in spec_sel])
    print("CAMERA LOAD:", [(fac[c["id"]].get("settlement"), c["catchment_diabetics"], c["screened"]) for c in camera_stats])


if __name__ == "__main__":
    main()
