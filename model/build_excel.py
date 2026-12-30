"""Write the pilot site plan workbook from ../output/model_results.json.

Scores in the 'GP sites – …' sheets are live Excel formulas: fill in physician ages or change the
flags / weights and the score, rank and acceptance probability recalculate.
"""
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output"
R = json.load(open(OUT / "model_results.json"))
P = R["params"]
K = R["kpi"]

F = "Arial"
H_FILL = PatternFill("solid", fgColor="1F3B4D")
H_FONT = Font(name=F, bold=True, color="FFFFFF", size=10)
BODY = Font(name=F, size=10)
BOLD = Font(name=F, size=10, bold=True)
BLUE = Font(name=F, size=10, color="0000FF")
GREEN = Font(name=F, size=10, color="008000")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
PRIMARY_FILL = PatternFill("solid", fgColor="D9EAD3")
BACKUP_FILL = PatternFill("solid", fgColor="F3F6F9")
THIN = Border(bottom=Side(style="thin", color="D0D7DE"))
WRAP = Alignment(wrap_text=True, vertical="top")
TOP = Alignment(vertical="top")

sites = {s["id"]: s for s in R["sites"]}
spec = {s["id"]: s for s in R["specialist_sites"]}
cam_stats = {c["id"]: c for c in R["camera_stats"]}

role = {}
for sl in R["slots"]:
    role[sl["primary"]] = f"Primary – slot {sl['slot']}"
    for i, b in enumerate(sl["backups"], 1):
        role[b["id"]] = f"Backup {i} – slot {sl['slot']}"
for i, r in enumerate(R["reserve"], 1):
    role.setdefault(r, f"Reserve #{i}")

wb = Workbook()


def header(ws, row, cols, widths=None):
    for j, c in enumerate(cols, 1):
        cell = ws.cell(row=row, column=j, value=c)
        cell.font, cell.fill = H_FONT, H_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[row].height = 42
    if widths:
        for j, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(j)].width = w


# =============================================================== Assumptions
A = wb.active
A.title = "Assumptions"
A["A1"] = "Model assumptions and weights"
A["A1"].font = Font(name=F, size=14, bold=True)
A["A2"] = "Blue values are inputs. Weights feed the live scores in the 'GP sites' sheets; network parameters need a model re-run (model/model.py)."
A["A2"].font = BODY
rows = [
    ("Score weights (must sum to 1)", None, None),
    ("Weight: diabetic demand nearby", P["weights"]["demand"], "Estimated diabetics living within 15 min drive of the site (normalised within Budapest / within Pest)"),
    ("Weight: patient access", P["weights"]["access"], "Short trips for the catchment + transport hub (Pest: district seat 1 / town 0.6 / village 0.3; Budapest: 0.8)"),
    ("Weight: office size", P["weights"]["size"], "Active practices at the address + estimated adults on their lists"),
    ("Weight: physician age", P["weights"]["physician"], "Younger lead physician scores higher; blank age = neutral 0.5"),
    ("Weight: readiness", P["weights"]["readiness"], "Co-located diabetology / eye clinic, pilot experience, practice community, organized provider, no vacancy"),
    ("Sum of weights", "=SUM(B5:B9)", "Should equal 1.00"),
    ("Network parameters", None, None),
    ("GP cameras (Budapest + Pest)", P["k_gp"], "Slide 28: 10 háziorvosi + 10 gondozói/szakrendelői kamera; slide 29: pilot = Budapest és Pest megye"),
    ("Diabetology / outpatient cameras (Budapest + Pest)", P["k_spec"], "Split between Budapest and Pest in proportion to diabetics (plan doc: szűrőpont népességarányosan)"),
    ("Participation (uptake)", P["uptake"], "Plan doc storage estimate: 60% participation"),
    ("Screenings per camera per year", P["capacity"], "≈15 min/exam (slide 4: <10 min exam + admin; Besenyei: 10–20 min), ~3 screening days/week, 46 weeks"),
    ("Drive time with no penalty (min)", P["t_free"], "Full participation up to this drive time"),
    ("Participation half-life (min)", P["half_life"], "Each further 15 min of driving halves participation (long tail: far villages still send some patients)"),
    ("Demand catchment (min)", P["catch_t"], "Used for the demand score"),
    ("Access catchment (min)", P["access_t"], "Used for the access score"),
    ("Backup search radius (min)", P["backup_radius"], "Backups must be within this drive time of the primary, in the same region"),
    ("Acceptance model", None, None),
    ("Base acceptance probability", P["accept_base"], "Assumption: many GPs will decline; a neutral site lands near 45%"),
    ("Acceptance span", P["accept_span"], "P(accept) = base + span × (0.5×physician + 0.3×readiness + 0.2×size)"),
    ("Screening outcomes (DIGI4Care HU close-out, n=98)", None, None),
    ("Negative", P["outcomes"]["negative"], "Stays in primary care, 12-month recall"),
    ("Positive", P["outcomes"]["positive"], "Priority referral to ophthalmology"),
    ("Not gradable", P["outcomes"]["ungradable"], "Repeat image or ophthalmology exam (slide 26)"),
    ("Severe share of positives", P["severe_share_of_positive"], "Sent straight to the Semmelweis Eye Clinic; the rest to the eye clinic nearest the camera"),
    ("Demand estimate", None, None),
    ("Diabetics in Pest county", K["by_region"]["Pest"]["diabetics_total"], "Plan doc: ~165k (population share of 1.2M); distributed by settlement age structure (KSH census 2022)"),
    ("Diabetics in Budapest", K["by_region"]["Budapest"]["diabetics_total"], "Same age-specific prevalence and calibration as Pest, applied to the 23 districts' age structure"),
    ("Network selection (re-run model/model.py after changing)", None, None),
    ("Access weight (beta)", P["beta_access"], "Objective = screened patients + beta × travel-weighted access of ALL eligible diabetics. Higher = more spread, shorter trips"),
    ("Budapest balance weight", P["balance"]["Budapest"], "Penalty per eligible diabetic a Budapest camera's nearest-camera catchment is off the fair share (Budapest eligible ÷ 12). Pest: 0, the access term spreads cameras there"),
    ("Patient choice sharpness (Huff gamma)", P["huff_gamma"], "How strongly patients prefer the nearest / best camera when several are within reach"),
    ("Min. drive between two cameras (min)", P["min_gap"], "No two cameras in the same building or next door"),
    ("Max cameras per settlement / district", P["max_per_settlement"], "Applies across the GP and diabetology tiers together"),
]
r0 = 4
for i, (k, v, note) in enumerate(rows):
    r = r0 + i
    A.cell(row=r, column=1, value=k)
    if v is None:
        A.cell(row=r, column=1).font = BOLD
        continue
    A.cell(row=r, column=1).font = BODY
    c = A.cell(row=r, column=2, value=v)
    c.font = BODY if isinstance(v, str) and v.startswith("=") else BLUE
    if isinstance(v, float) and v <= 1:
        c.number_format = "0.0%" if k in ("Participation (uptake)", "Negative", "Positive", "Not gradable", "Severe share of positives") else "0.00"
    elif isinstance(v, (int, float)):
        c.number_format = "#,##0"
    A.cell(row=r, column=3, value=note).font = BODY
A.column_dimensions["A"].width = 46
A.column_dimensions["B"].width = 12
A.column_dimensions["C"].width = 110
W_DEM, W_ACC, W_SIZE, W_PHY, W_RDY = "Assumptions!$B$5", "Assumptions!$B$6", "Assumptions!$B$7", "Assumptions!$B$8", "Assumptions!$B$9"
ACC_T = "Assumptions!$B$19"
ACC_BASE, ACC_SPAN = "Assumptions!$B$22", "Assumptions!$B$23"
assert A["A19"].value.startswith("Access catchment") and A["A22"].value.startswith("Base acceptance") \
    and A["A23"].value.startswith("Acceptance span") and A["A5"].value.startswith("Weight: diabetic")

# =============================================================== GP sites – <region>
GP_COLS = ["Site ID", "Rank in region", "Settlement / district", "District (járás)", "Address", "Active practices", "Vacant practices",
           "Est. adults on lists", "Est. diabetics on lists", "Diabetics ≤15 min drive", "Mean drive time, 30-min catchment (min)",
           "Hub factor", "Lead physician age (fill in)", "Diabetology on site (1/0)", "Eye clinic on site (1/0)", "Prior DR pilot (1/0)",
           "Practice community (1/0)", "Organized provider (1/0)", "Vacancy at site (1/0)", "Demand (0–1)", "Access (0–1)", "Size (0–1)",
           "Physician (0–1)", "Readiness (0–1)", "SCORE (0–100)", "P(accept)", "Role in pilot plan", "Physicians", "Practice operators",
           "Phone", "NEAK HSZ codes", "Latitude", "Longitude", "Geocode precision"]
GP_W = [8, 7, 18, 18, 34, 9, 9, 10, 10, 11, 12, 8, 11, 10, 9, 9, 10, 10, 9, 8, 8, 8, 9, 9, 9, 9, 20, 40, 40, 22, 30, 10, 10, 10]


def gp_sheet_for(region):
    ws = wb.create_sheet(f"GP sites – {region}")
    header(ws, 1, GP_COLS, GP_W)
    ws.freeze_panes = "D2"
    ordered = sorted([s for s in R["sites"] if s["region"] == region], key=lambda s: s["score_rank"])
    last = len(ordered) + 1
    for i, s in enumerate(ordered):
        r = i + 2
        vals = [s["id"], None, s["settlement"], s["jaras"], s["address"], s["n_active"], s["n_vacant"], s["est_adults"],
                s["est_diabetics_on_list"], s["demand_raw"], s["mean_travel_raw"], s["hub"], s.get("physician_age"), s["flag_dm"],
                s["flag_eye"], s["flag_pilot"], s["flag_pk"], s["flag_org"]]
        for j, v in enumerate(vals, 1):
            ws.cell(row=r, column=j, value=v).font = BODY
        for j in range(13, 19):
            ws.cell(row=r, column=j).fill = INPUT_FILL
            ws.cell(row=r, column=j).font = BLUE
        ws.cell(row=r, column=2, value=f"=RANK(Y{r},$Y$2:$Y${last},0)")
        ws.cell(row=r, column=19, value=f"=IF(G{r}>0,1,0)")
        ws.cell(row=r, column=20, value=f"=(LN(MAX(1,J{r}))-LN(MAX(1,MIN($J$2:$J${last}))))/(LN(MAX($J$2:$J${last}))-LN(MAX(1,MIN($J$2:$J${last}))))")
        ws.cell(row=r, column=21, value=f"=0.6*MAX(0,1-K{r}/{ACC_T})+0.4*L{r}")
        ws.cell(row=r, column=22, value=f"=0.6*MIN(1,LN(F{r})/LN(7))+0.4*(H{r}-MIN($H$2:$H${last}))/(MAX($H$2:$H${last})-MIN($H$2:$H${last}))")
        ws.cell(row=r, column=23, value=f'=IF(M{r}="",0.5,MAX(0,MIN(1,(70-M{r})/35)))')
        ws.cell(row=r, column=24, value=f"=MAX(0,MIN(1,0.3+0.25*N{r}+0.15*O{r}+0.3*P{r}+0.15*Q{r}+0.1*R{r}-0.2*S{r}))")
        ws.cell(row=r, column=25, value=f"=100*({W_DEM}*T{r}+{W_ACC}*U{r}+{W_SIZE}*V{r}+{W_PHY}*W{r}+{W_RDY}*X{r})")
        ws.cell(row=r, column=26, value=f"={ACC_BASE}+{ACC_SPAN}*(0.5*W{r}+0.3*X{r}+0.2*V{r})")
        for j in (2, 19, 20, 21, 22, 23, 24, 25, 26):
            ws.cell(row=r, column=j).font = BODY
        for j in (20, 21, 22, 23, 24):
            ws.cell(row=r, column=j).number_format = "0.00"
        ws.cell(row=r, column=26).number_format = "0%"
        ws.cell(row=r, column=25).number_format = "0.0"
        ws.cell(row=r, column=25).font = BOLD
        for j in (8, 9, 10):
            ws.cell(row=r, column=j).number_format = "#,##0"
        tail = [role.get(s["id"], ""), "; ".join(s["doctors"]), "; ".join(s["providers"]), "; ".join(s["phones"]),
                ", ".join(s["hsz"]), round(s["lat"], 6), round(s["lon"], 6), s["geo_level"]]
        for j, v in enumerate(tail, 27):
            ws.cell(row=r, column=j, value=v).font = BODY
        if role.get(s["id"], "").startswith("Primary"):
            for j in range(1, len(GP_COLS) + 1):
                if j not in range(13, 19):
                    ws.cell(row=r, column=j).fill = PRIMARY_FILL
    ws.auto_filter.ref = f"A1:{get_column_letter(len(GP_COLS))}{last}"
    ws.conditional_formatting.add(f"Y2:Y{last}", ColorScaleRule(start_type="min", start_color="F8F9FA", end_type="max", end_color="63BE7B"))
    ws["M1"].comment = Comment("Fill in the age of the lead physician (years). Younger = higher score. Blank = neutral (0.5). "
                               "Ages are not in any open dataset; look them up for the shortlisted sites only.", "model")
    ws["Y1"].comment = Comment("100 × weighted sum of the five components; weights on the Assumptions sheet. "
                               "Demand and size are normalised within this region.", "model")
    ws["Z1"].comment = Comment("Modelled probability that the site agrees to host the camera (used to size the backup list).", "model")
    ws["J1"].comment = Comment("Estimated diabetics whose home area is within 15 min drive (OSRM road network).", "model")
    return last


last_by_region = {reg: gp_sheet_for(reg) for reg in P["regions"]}

# =============================================================== Pilot plan
PP = wb.create_sheet("Pilot plan", 0)
PP["A1"] = "Budapest + Pest county DR-screening pilot: proposed camera sites"
PP["A1"].font = Font(name=F, size=15, bold=True)
q = K["quota"]
PP["A2"] = (f"20 cameras split by diabetics: Budapest {q['gp|Budapest']} GP + {q['spec|Budapest']} diabetology, "
            f"Pest {q['gp|Pest']} GP + {q['spec|Pest']} diabetology. Each GP slot has a primary and {P['n_backups']} backups in the same area. "
            f"Expected screenings in year 1: {K['screenings_per_year']:,}. Diabetics within 20 min of a camera: {K['pct_within_20']}%. "
            f"GP slots expected to be filled: {K['expected_slots_filled_with_backups']} of 10 with backups vs {K['expected_slots_filled_without_backups']} without.")
PP["A2"].font = BODY
PP["A2"].alignment = WRAP
PP.merge_cells("A2:R2")
PP.row_dimensions[2].height = 46
PP["A3"] = "Use 'Contact status' to track outreach. Work down each slot: contact the primary first, then Backup 1, 2, 3."
PP["A3"].font = Font(name=F, size=10, italic=True)
cols = ["Slot", "Region", "Role", "Site ID", "Settlement / district", "Address", "Physicians", "Practice operators", "Phone",
        "Active practices", "Diabetics ≤15 min", "Score (live)", "P(accept) (live)", "Recovers % of primary's value",
        "Drive from primary (min)", "Slot fill probability", "Why this site", "Contact status"]
header(PP, 5, cols, [6, 10, 10, 9, 18, 34, 34, 30, 18, 9, 10, 8, 9, 11, 9, 9, 50, 14])
dv = DataValidation(type="list", formula1='"Not contacted,Contacted,Interested,Accepted,Declined"', allow_blank=True)
PP.add_data_validation(dv)


def why(s, primary=False):
    bits = []
    cs = cam_stats.get(s["id"])
    if primary and cs:
        bits.append(f"{cs['catchment_diabetics']:,} diabetics have this as their nearest camera")
    if primary and s["score_rank"] > 40:
        where = "even coverage of Budapest" if s["region"] == "Budapest" else "short trips in an under-served area"
        bits.append(f"chosen for its location, the best spot for {where} (office score rank #{s['score_rank']} in {s['region']})")
    if s["flag_pilot"]:
        bits.append("ran the DIGI4Care DR pilot")
    if s["n_active"] >= 3:
        bits.append(f"{s['n_active']}-practice health centre")
    if s["flag_dm"]:
        bits.append("diabetology on site")
    if s["flag_eye"]:
        bits.append("eye clinic on site")
    if s["flag_pk"]:
        bits.append("practice community")
    if s["hub"] == 1.0:
        bits.append("district seat (transport hub)")
    if s["n_vacant"]:
        bits.append(f"note: {s['n_vacant']} vacant practice(s)")
    return "; ".join(bits)


r = 6
for sl in R["slots"]:
    reg = sl["region"]
    ws_name = f"GP sites – {reg}"
    last = last_by_region[reg]
    lookup = f"'{ws_name}'!$A$2:$A${last}"
    chain = [(sl["primary"], "Primary", None)] + [(b["id"], f"Backup {i}", b) for i, b in enumerate(sl["backups"], 1)]
    for sid, rl, b in chain:
        s = sites[sid]
        vals = [sl["slot"], reg, rl, sid, s["settlement"], s["address"], "; ".join(s["doctors"]), "; ".join(s["providers"]),
                "; ".join(s["phones"]), s["n_active"], s["demand_raw"]]
        for j, v in enumerate(vals, 1):
            c = PP.cell(row=r, column=j, value=v)
            c.font = BOLD if rl == "Primary" and j in (3, 5) else BODY
            c.alignment = WRAP if j in (6, 7, 8) else TOP
        PP.cell(row=r, column=11).number_format = "#,##0"
        PP.cell(row=r, column=12, value=f"=INDEX('{ws_name}'!$Y$2:$Y${last},MATCH(D{r},{lookup},0))").number_format = "0.0"
        PP.cell(row=r, column=13, value=f"=INDEX('{ws_name}'!$Z$2:$Z${last},MATCH(D{r},{lookup},0))").number_format = "0%"
        for j in (12, 13):
            PP.cell(row=r, column=j).font = GREEN
        if b:
            PP.cell(row=r, column=14, value=b["recovery_pct"] / 100).number_format = "0%"
            PP.cell(row=r, column=15, value=b["minutes_from_primary"]).number_format = "0"
        else:
            PP.cell(row=r, column=16, value=sl["fill_probability"]).number_format = "0%"
        for j in (14, 15, 16):
            PP.cell(row=r, column=j).font = BODY
        PP.cell(row=r, column=17, value=why(s, rl == "Primary")).alignment = WRAP
        PP.cell(row=r, column=17).font = BODY
        c = PP.cell(row=r, column=18, value="Not contacted")
        c.fill, c.font = INPUT_FILL, BODY
        dv.add(c)
        for j in range(1, 19):
            if j != 18:
                PP.cell(row=r, column=j).fill = PRIMARY_FILL if rl == "Primary" else BACKUP_FILL
            PP.cell(row=r, column=j).border = THIN
        r += 1
    r += 1

r += 1
PP.cell(row=r, column=1, value="Diabetology / outpatient camera sites (second tier, slide 28)").font = Font(name=F, size=12, bold=True)
r += 1
header(PP, r, ["#", "Region", "Tier", "Site ID", "Institution", "Address", "Units on site", "", "Phone",
               "Eye clinic on site", "Expected screenings / yr", "Diabetics with this as nearest camera", "", "", "", "", "Why this site", "Contact status"])
r += 1
for i, sid in enumerate(sorted(R["spec_selected"], key=lambda x: (P["regions"].index(spec[x]["region"]), x)), 1):
    s = spec[sid]
    vals = [i, s["region"], "Diabetology", sid, s["name"], s["address"], "; ".join(s["units"]), "", s["phone"],
            "yes" if s["ophthalmology"] else "no", R["attended_by_site"].get(sid, 0), cam_stats[sid]["catchment_diabetics"]]
    for j, v in enumerate(vals, 1):
        c = PP.cell(row=r, column=j, value=v)
        c.font = BODY
        c.alignment = WRAP if j in (5, 6, 7) else TOP
        c.border = THIN
    PP.cell(row=r, column=11).number_format = "#,##0"
    PP.cell(row=r, column=12).number_format = "#,##0"
    shared = [g for g in R["sites"] if abs(g["lat"] - s["lat"]) < 0.0008 and abs(g["lon"] - s["lon"]) < 0.0012]
    txt = "Diabetics already attend here for annual check-ups; " + ("eye clinic on site for referrals" if s["ophthalmology"] else "complements the GP network")
    if shared:
        txt += "; same building as GP site " + ", ".join(f"{g['id']} ({g['n_active']} practices)" for g in shared)
    PP.cell(row=r, column=17, value=txt).alignment = WRAP
    PP.cell(row=r, column=17).font = BODY
    c = PP.cell(row=r, column=18, value="Not contacted")
    c.fill, c.font = INPUT_FILL, BODY
    dv.add(c)
    r += 1
PP.freeze_panes = "A6"

# =============================================================== Camera balance
CB = wb.create_sheet("Camera balance")
CB["A1"] = "Is the network population-proportional? Diabetics per camera catchment"
CB["A1"].font = Font(name=F, size=13, bold=True)
CB["A2"] = ("Catchment = diabetics whose nearest pilot camera is this one (drive time). 100% = average camera. "
            "Expected demand = patients who would come in year 1 before the 3,500 capacity cap.")
CB["A2"].font = BODY
header(CB, 4, ["Camera", "Region", "Tier", "Site", "Catchment diabetics", "vs. average camera", "Expected demand (patients/yr)",
               "Screened (capacity 3,500)", "Unserved demand"], [9, 10, 12, 50, 13, 12, 14, 13, 12])
n_cam = len(R["camera_stats"])
first, lastc = 5, 4 + n_cam
for i, c in enumerate(sorted(R["camera_stats"], key=lambda c: -c["catchment_diabetics"])):
    rr = first + i
    x = sites.get(c["id"]) or spec.get(c["id"])
    name = (x.get("settlement") or "") + " – " + (x.get("name") if c["tier"] == "spec" else x.get("address"))
    vals = [c["id"], c["region"], "GP office" if c["tier"] == "gp" else "Diabetology", name, c["catchment_diabetics"], None,
            c["demand_load"], c["screened"], None]
    for j, v in enumerate(vals, 1):
        CB.cell(row=rr, column=j, value=v).font = BODY
    CB.cell(row=rr, column=6, value=f"=E{rr}/AVERAGE($E${first}:$E${lastc})").number_format = "0%"
    CB.cell(row=rr, column=9, value=f"=MAX(0,G{rr}-H{rr})").number_format = "#,##0"
    for j in (5, 7, 8):
        CB.cell(row=rr, column=j).number_format = "#,##0"
    for j in (6, 9):
        CB.cell(row=rr, column=j).font = BODY
CB.conditional_formatting.add(f"F{first}:F{lastc}", ColorScaleRule(start_type="num", start_value=0.3, start_color="9EC5F4",
                                                                    mid_type="num", mid_value=1, mid_color="FFFFFF",
                                                                    end_type="num", end_value=2, end_color="F8696B"))

# =============================================================== Areas
S = wb.create_sheet("Areas")
cols = ["Code", "Settlement / district", "Region", "District (járás)", "Population 2025", "Aged 65+ (est.)", "Est. diabetics",
        "Diabetics per 1,000", "Nearest pilot camera", "Drive to nearest pilot camera (min)", "Screened in pilot year (model)"]
header(S, 1, cols, [9, 22, 10, 20, 12, 11, 11, 10, 12, 12, 12])
areas = [dict(a, region="Budapest") for a in R["bp_districts"]] + [dict(a, region="Pest") for a in R["settlements"]]
areas.sort(key=lambda x: (x["region"] != "Budapest", -x["diabetics"]))
for i, s in enumerate(areas):
    rr = i + 2
    vals = [s["code"], s["name"], s["region"], s["jaras"], s["pop"], s["pop65"], s["diabetics"], None, s["nearest_pilot_site"],
            s["minutes_to_nearest"], s["attended_in_pilot"]]
    for j, v in enumerate(vals, 1):
        S.cell(row=rr, column=j, value=v).font = BODY
    S.cell(row=rr, column=8, value=f"=IF(E{rr}>0,1000*G{rr}/E{rr},0)").number_format = "0.0"
    S.cell(row=rr, column=8).font = BODY
    for j in (5, 6, 7, 11):
        S.cell(row=rr, column=j).number_format = "#,##0"
lr = len(areas) + 1
S.freeze_panes = "C2"
S.auto_filter.ref = f"A1:K{lr}"
S.conditional_formatting.add(f"J2:J{lr}", ColorScaleRule(start_type="num", start_value=5, start_color="63BE7B", mid_type="num", mid_value=20,
                                                          mid_color="FFEB84", end_type="num", end_value=40, end_color="F8696B"))
S.cell(row=lr + 2, column=1, value="Total").font = BOLD
for j in (5, 6, 7, 11):
    col = get_column_letter(j)
    c = S.cell(row=lr + 2, column=j, value=f"=SUM({col}2:{col}{lr})")
    c.font, c.number_format = BOLD, "#,##0"

# =============================================================== Practices
PR = wb.create_sheet("Practices")
cols = ["NEAK HSZ code", "Site ID", "Region", "Settlement / district", "Address", "Physician", "Practice operator", "Phone",
        "Type (F adult / V mixed)", "Vacant", "Est. adults on list", "Est. diabetics on list", "District (járás)"]
header(PR, 1, cols, [12, 8, 10, 18, 30, 28, 30, 18, 10, 8, 11, 11, 20])
for i, p in enumerate(sorted(R["practices"], key=lambda x: (x["region"], str(x["telepules"]), str(x["cim"])))):
    rr = i + 2
    vals = [p["hsz"], p["site_id"], p["region"], p["telepules"], p["cim"], p["orvos"], p["szolgaltato"], p["tel"], p["tipus"],
            "yes" if p["vacant"] in (True, "True") else "", round(float(p["est_adults"])), round(float(p["est_diabetics"])), p["jaras"]]
    for j, v in enumerate(vals, 1):
        PR.cell(row=rr, column=j, value=v).font = BODY
    PR.cell(row=rr, column=11).number_format = "#,##0"
    PR.cell(row=rr, column=12).number_format = "#,##0"
PR.freeze_panes = "B2"
PR.auto_filter.ref = f"A1:M{len(R['practices']) + 1}"

# =============================================================== Outpatient sites
SP = wb.create_sheet("Outpatient sites")
cols = ["Site ID", "Region", "Institution", "Settlement / district", "Address", "Diabetology", "Eye clinic", "Selected for pilot",
        "Expected screenings / yr", "Units", "Phone"]
header(SP, 1, cols, [8, 10, 40, 18, 30, 11, 10, 11, 12, 60, 16])
for i, s in enumerate(sorted(R["specialist_sites"], key=lambda x: (x["region"], x["settlement"]))):
    rr = i + 2
    vals = [s["id"], s["region"], s["name"], s["settlement"], s["address"], "yes" if s["diabetology"] else "",
            "yes" if s["ophthalmology"] else "", "yes" if s["id"] in R["spec_selected"] else "",
            R["attended_by_site"].get(s["id"], 0) or None, "; ".join(s["units"]), s["phone"]]
    for j, v in enumerate(vals, 1):
        SP.cell(row=rr, column=j, value=v).font = BODY
    SP.cell(row=rr, column=9).number_format = "#,##0"

# =============================================================== Read me
RM = wb.create_sheet("Read me", 0)
RM.column_dimensions["A"].width = 30
RM.column_dimensions["B"].width = 120
RM["A1"] = "Budapest + Pest county DR-screening pilot – site selection model"
RM["A1"].font = Font(name=F, size=15, bold=True)
lines = [
    ("What this is", "A ranked plan for the 20 non-mydriatic fundus cameras of the pilot (slide 28: 10 GP + 10 diabetology cameras; slide 29: Budapest and Pest county, central SE Reading Center), with three backups per GP slot because many GPs are expected to decline."),
    ("How cameras are split", f"In proportion to diabetics (plan doc: szűrőpont népességarányosan): Budapest {q['gp|Budapest']} GP + {q['spec|Budapest']} diabetology, Pest {q['gp|Pest']} GP + {q['spec|Pest']} diabetology. The 'Camera balance' sheet shows how many diabetics each camera serves."),
    ("How sites are scored", "Score 0–100 = 30% diabetic demand within 15 min drive + 20% patient access (short trips, transport hub) + 20% office size (active practices, list size) + 15% physician age (younger is better) + 15% readiness (diabetology or eye clinic on site, prior DR pilot, practice community, organized provider, no vacancies). Demand and size are compared within Budapest and within Pest separately."),
    ("How the network is chosen", "All 20 cameras are optimised together (greedy start + swap improvement). Patients choose among cameras in reach (most go to the nearest, some to the next best), participation halves for every 15 min of driving beyond 10, and each camera screens at most 3,500 a year. The objective adds (1) diabetics screened in year 1, weighted by site score, and (2) half-weight credit for how close EVERY eligible diabetic lives to a camera, which spreads the network and penalises long trips. Max one camera per settlement or Budapest district, none in the same building. Patients may cross the city boundary."),
    ("How backups are chosen", "For each primary the model tests every other office in the same region within 20 min drive and asks: if the primary declines, how much of its value does this office recover? The three offices with the best recovered value × probability of accepting make the list, and they are listed (and should be contacted) by recovered value: when you go down a list until someone accepts, starting with the most valuable office gives the best expected result whatever the acceptance chances. A Monte Carlo simulation (20,000 runs) gives each slot's fill probability."),
    ("Balanced coverage", "In Budapest every diabetic lives within about 15 minutes of several candidate offices, so the model also spreads the cameras so that each serves a similar number of diabetics (catchments within 1.6× of each other). In Pest the barrier is distance, so the access term spreads the cameras instead; balancing Pest catchments by population would pull cameras into the dense agglomeration ring and lengthen rural trips."),
    ("What you can edit", "Yellow cells. In 'GP sites – Budapest / Pest': lead physician age and the 1/0 readiness flags; score, rank and P(accept) recalculate. In 'Assumptions': the weights (live) and parameters (re-run the model). In 'Pilot plan': contact status. Re-running model/model.py reads your ages and flags back from this workbook and re-optimises; save a copy first because contact statuses are overwritten."),
    ("Physician age", "Not available in any open dataset. The OKFŐ registry (kereso.okfo.gov.hu) is CAPTCHA-protected and was not scraped. All ages are blank, so every site gets the neutral 0.5. Fill in ages for the shortlisted sites (primaries + backups) and the ranking updates."),
    ("Data sources", "NEAK: Háziorvosi szolgálatok (contracted GP services, Nov 2026) and Járóbeteg-szakellátó intézmények (adult diabetology and eye units; paediatric units excluded). KSH: 2022 census population by 10-year age band per settlement / Budapest district (nepszamlalas2022.ksh.hu, WBS003) and Helységnévtár 2025. Geocoding: OpenStreetMap Nominatim. Drive times: OSRM on OpenStreetMap roads. Context: plan document v2, Besenyei interview (2026-11-12), conference slides (2026-11-13)."),
    ("Known limits", "Diabetics are estimated (age-structure model), not counted from GP registers; patients are split evenly among the practices serving a settlement or district. Budapest demand is located at GP practice addresses (a proxy for where patients live). Drive times are by car; in Budapest most patients will use public transport, so real trips are longer but the ranking of nearby sites is similar. The 165k Pest total follows the plan document; NEAK's registered-diabetic rate (5.26%) implies ~71k diagnosed patients, which changes absolute numbers but not the ranking. Readiness flags for practice communities are partial."),
    ("Privacy", "Physician names and phone numbers come from NEAK's public list. If you add ages, keep this workbook internal to the project."),
]
for i, (a, b) in enumerate(lines):
    RM.cell(row=3 + i, column=1, value=a).font = BOLD
    c = RM.cell(row=3 + i, column=2, value=b)
    c.font, c.alignment = BODY, WRAP
    RM.row_dimensions[3 + i].height = 64
r = 3 + len(lines) + 1
RM.cell(row=r, column=1, value="Key numbers (model run)").font = Font(name=F, size=12, bold=True)
RM.cell(row=r, column=2, value="Total  |  Budapest  |  Pest").font = BOLD
bp, pe = K["by_region"]["Budapest"], K["by_region"]["Pest"]
kp = [("Diabetics (est.)", K["diabetics_total"], bp["diabetics_total"], pe["diabetics_total"], "{:,}"),
      ("Cameras", K["cameras"], bp["cameras"], pe["cameras"], "{}"),
      ("Diabetics per camera", K["diabetics_per_camera"], bp["diabetics_per_camera"], pe["diabetics_per_camera"], "{:,}"),
      ("Residents screened in pilot year", K["screenings_of_residents"], bp["screenings_of_residents"], pe["screenings_of_residents"], "{:,}"),
      ("Diabetics ≤15 min from a camera", K["pct_within_15"], bp["pct_within_15"], pe["pct_within_15"], "{}%"),
      ("Diabetics ≤20 min from a camera", K["pct_within_20"], bp["pct_within_20"], pe["pct_within_20"], "{}%"),
      ("Diabetics ≤30 min from a camera", K["pct_within_30"], bp["pct_within_30"], pe["pct_within_30"], "{}%"),
      ("Average drive for screened patients (min)", K["mean_travel_screened"], bp["mean_travel_screened"], pe["mean_travel_screened"], "{}")]
for i, (a, t, b_, p_, f) in enumerate(kp):
    RM.cell(row=r + 1 + i, column=1, value=a).font = BODY
    RM.cell(row=r + 1 + i, column=2, value=f"{f.format(t)}  |  {f.format(b_)}  |  {f.format(p_)}").font = BODY
rr = r + 2 + len(kp)
for a, v in [("Expected GP slots filled – primaries only", K["expected_slots_filled_without_backups"]),
             ("Expected GP slots filled – with 3 backups", K["expected_slots_filled_with_backups"]),
             ("Expected referrals per year (positive + not gradable)", K["outcomes"]["positive"] + K["outcomes"]["ungradable"])]:
    RM.cell(row=rr, column=1, value=a).font = BODY
    c = RM.cell(row=rr, column=2, value=v)
    c.font, c.alignment = BODY, Alignment(horizontal="left")
    c.number_format = "#,##0.0" if isinstance(v, float) else "#,##0"
    rr += 1

wb.calculation.fullCalcOnLoad = True
dest = OUT / "Pest_DR_pilot_sites.xlsx"
wb.save(dest)
print("saved", dest)
