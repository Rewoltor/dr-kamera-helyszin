"""Hungarian list of every selected institution (GP cameras + backups, diabetology cameras, referral eye clinics,
Reading Center) -> output/DR_pilot_intezmenyek.xlsx. Reads output/model_results.json."""
import json, re
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
R = json.load(open(ROOT / "output" / "model_results.json"))
GP = {x["id"]: x for x in R["sites"]}
SP = {x["id"]: x for x in R["specialist_sites"]}
LOWER = {"utca", "u.", "út", "útja", "tér", "tere", "köz", "krt.", "körút", "sétány", "fasor", "sor", "park", "lakótelep", "dűlő", "lépcső", "rakpart", "vezér"}


def addr(a):
    """'1112 Budapest, MENYECSKE UTCA 17.' -> '1112 Budapest, Menyecske utca 17.'"""
    head, _, street = a.partition(", ")
    if street and sum(ch.isupper() for ch in street) > .8 * sum(ch.isalpha() for ch in street):
        street = " ".join(w.lower() if w.lower() in LOWER else w[:1] + w[1:].lower() for w in street.split())
    return f"{head}, {street}" if street else a


def area(s):
    return s["settlement"].replace("Budapest ", "").replace(" kerület", " ker.") if s["region"] == "Budapest" else s["settlement"]


REG = {"Budapest": "Budapest", "Pest": "Pest vármegye"}
eye_of = {f: r for f, r in R["referral"].items()}
camera_ids = set(R["gp_selected"]) | set(R["spec_selected"])

# ------------------------------------------------------------------ rows
gp_rows = []
for sl in R["slots"]:
    p = GP[sl["primary"]]
    ref = eye_of[sl["primary"]]
    chain = [("Első kör (kamera)", p, None)] + [(f"{i + 1}. tartalék", GP[b["id"]], b["minutes_from_primary"]) for i, b in enumerate(sl["backups"])]
    for role, s, mins in chain:
        gp_rows.append([sl["slot"], REG[s["region"]], area(s), role, addr(s["address"]), "; ".join(s["doctors"]), "; ".join(s["providers"]),
                        "; ".join(s["phones"]), s["n_active"], s["n_vacant"], mins,
                        SP[ref["eye_clinic"]]["name"] if role.startswith("Első") else None])

spec_rows = []
for f in R["spec_selected"]:
    s = SP[f]
    spec_rows.append([REG[s["region"]], area(s) if s["region"] == "Budapest" and "kerület" in s["settlement"] else s["settlement"], s["name"],
                      addr(s["address"]), s.get("phone") or "", "igen" if s["ophthalmology"] else "nem"])

eye_rows = []
for f in R["gp_selected"] + R["spec_selected"]:
    cam = GP.get(f) or SP[f]
    ref = eye_of[f]
    e = SP[ref["eye_clinic"]]
    eye_rows.append([REG[cam["region"]], ("Háziorvosi" if f in GP else "Diabetológiai"), area(cam) if "kerület" in cam["settlement"] or f in GP else cam["settlement"],
                     addr(cam["address"]), e["name"], addr(e["address"]), e.get("phone") or "",
                     "igen" if ref["minutes"] < 0.3 else "nem", round(ref["minutes"], 1)])

se = R["se_clinic"]

# combined list: every institution once
seen, all_rows = set(), []
def add(kind, region, name, address, phone, note):
    key = (name, address)
    if key in seen:
        return
    seen.add(key)
    all_rows.append([len(all_rows) + 1, kind, region, name, address, phone, note])

add("Leletezőközpont", "Budapest", se["name"].replace(" (Reading Center)", ""), se["address"], "", "Ide fut be minden kamera képe")
for sl in R["slots"]:
    p = GP[sl["primary"]]
    add("Háziorvosi rendelő – első kör", REG[p["region"]], area(p) + " háziorvosi rendelő", addr(p["address"]), "; ".join(p["phones"]), f"{sl['slot']}. kamerahely")
for f in R["spec_selected"]:
    s = SP[f]
    add("Diabetológiai szakrendelés", REG[s["region"]], s["name"], addr(s["address"]), s.get("phone") or "", "Kamerahely; szemészet egy épületben" if s["ophthalmology"] else "Kamerahely")
for f in R["gp_selected"]:
    e = SP[eye_of[f]["eye_clinic"]]
    add("Szemészet (beutalás)", REG[e["region"]], e["name"], addr(e["address"]), e.get("phone") or "", f"Beutalási hely: {area(GP[f])} háziorvosi kamera")
for sl in R["slots"]:
    for i, b in enumerate(sl["backups"]):
        s = GP[b["id"]]
        add("Háziorvosi rendelő – tartalék", REG[s["region"]], area(s) + " háziorvosi rendelő", addr(s["address"]), "; ".join(s["phones"]),
            f"{sl['slot']}. kamerahely {i + 1}. tartaléka")

# ------------------------------------------------------------------ workbook
F = "Arial"
HEAD = PatternFill("solid", fgColor="1F2D6B")
PRIM = PatternFill("solid", fgColor="E8EDF8")
thin = Border(bottom=Side(style="thin", color="D5D7DD"))
wb = Workbook()


def sheet(ws, title, note, headers, rows, widths, highlight=None):
    ws.title = title
    ws["A1"] = title
    ws["A1"].font = Font(name=F, size=14, bold=True, color="1F2D6B")
    ws["A2"] = note
    ws["A2"].font = Font(name=F, size=10, italic=True, color="555A66")
    for j, h in enumerate(headers, 1):
        c = ws.cell(row=4, column=j, value=h)
        c.font = Font(name=F, bold=True, color="FFFFFF")
        c.fill = HEAD
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for i, r in enumerate(rows, 5):
        for j, v in enumerate(r, 1):
            c = ws.cell(row=i, column=j, value=v)
            c.font = Font(name=F, bold=bool(highlight and highlight(r)))
            c.alignment = Alignment(vertical="top", wrap_text=True)
            c.border = thin
            if highlight and highlight(r):
                c.fill = PRIM
    for j, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.row_dimensions[4].height = 32
    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:{get_column_letter(len(headers))}{4 + len(rows)}"


sheet(wb.active, "Összes intézmény",
      "Minden kiválasztott intézmény egyszer. Szűrhető a Típus oszlop szerint. Forrás: NEAK háziorvosi szolgálatok és járóbeteg-intézmények; helyszínmodell (output/model_results.json).",
      ["#", "Típus", "Régió", "Intézmény", "Cím", "Telefon", "Megjegyzés"], all_rows, [5, 30, 15, 52, 44, 26, 40])
sheet(wb.create_sheet(), "Háziorvosi rendelők",
      "10 első körös kamerahely (kiemelve), mindegyik után 3 tartalék abban a sorrendben, ahogy megkeresnénk őket.",
      ["Kamerahely", "Régió", "Kerület / település", "Szerep", "Cím", "Orvosok", "Szolgáltatók", "Telefon", "Aktív praxisok",
       "Betöltetlen praxisok", "Autóval az első körös helytől (perc)", "Beutalási szemészet"],
      gp_rows, [11, 15, 18, 18, 40, 40, 40, 26, 10, 11, 14, 40], highlight=lambda r: r[3].startswith("Első"))
sheet(wb.create_sheet(), "Diabetológiák",
      "10 diabetológiai szakrendelés kamerával. Mind a tízben van szemészet is, így a beutalás egy épületen belül marad.",
      ["Régió", "Kerület / település", "Intézmény", "Cím", "Telefon", "Szemészet egy épületben"], spec_rows, [15, 18, 56, 44, 18, 14])
sheet(wb.create_sheet(), "Beutalási szemészetek",
      "Minden kamerához a legközelebbi szemészet (autós menetidő szerint), ahová a pozitív lelettel rendelkező betegeket beutaljuk.",
      ["Régió", "Kamera típusa", "Kamerahely", "Kamerahely címe", "Szemészet", "Szemészet címe", "Telefon", "Egy épületben", "Autóval (perc)"],
      eye_rows, [15, 14, 18, 40, 52, 40, 18, 12, 10])

out = ROOT / "output" / "DR_pilot_intezmenyek.xlsx"
wb.save(out)
print("saved", out, "| összes:", len(all_rows), "| háziorvosi sorok:", len(gp_rows))
