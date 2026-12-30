# Diabéteszes Retinopátia Szűrőhálózat — Kamerák helyszínválasztása (Budapest + Pest megye)

Ez a projekt azt segít eldönteni, hogy a **20 darab fundus kamerát** (10 háziorvosi rendelő + 10 diabetológiai / szakrendelői helyszín) hova érdemes telepíteni Budapesten és Pest megyében, hogy a lehető legtöbb cukorbeteg gyorsan, arányosan és fennakadásmentesen eljusson szemfenék-szűrésre.

---

## Mit találsz ebben a mappában? (Kódolás nélkül is megnyitható)

Az `output/` mappában minden kész eredmény megtalálható, ezeket programozás nélkül, egyből meg tudod nyitni:

- **`output/Pest_DR_pilot_map.html`** — Interaktív térkép a kiválasztott 20 kameráról, a tartalék helyszínekről és a lefedettségről (nyisd meg Chrome-ban / Safariban).
- **`output/Pest_DR_patient_flow.html`** — Animált betegút-szimuláció (otthon → szűrőkamera → Semmelweis Olvasóközpont → negatív lelet vagy szemészeti szakrendelés).
- **`output/Pest_DR_pilot_sites.xlsx`** — A teljes döntéstámogató Excel tábla élő képletekkel: kiválasztott helyszínek, 3-3 tartalék praxis, minden pontozott háziorvosi rendelő és a feltételezések.
- **`output/DR_pilot_intezmenyek.xlsx`** — Tiszta, magyar nyelvű intézménylista (elsődleges és tartalék kamerák, beutaló szemészetek, Olvasóközpont).

---

## Milyen adatbázisokat használtunk?

Minden felhasznált adat **nyilvános, hivatalos vagy nyílt forráskódú** adatbázisból származik (betegadat nincs a projektben):

1. **KSH 2022-es népszámlálás + KSH 2025-ös Helységnévtár** — település- és kerületszintű felnőtt népesség, 10 éves korcsoportok szerint.
2. **Magyar diabétesz-prevalencia korcsoportonként** — hazai epidemiológiai görbe (*Tóth és mtsai., BJO 2016/2017*), amelyből a modell kiszámítja az egyes települések és kerületek becsült cukorbeteg-létszámát (~388 ezer fő a régióban).
3. **NEAK nyilvános törzsadatok** — az összes aktív háziorvosi praxis (`neak_haziorvosi_szolgalatok.xlsx`) és járóbeteg-szakrendelő / diabetológia / szemészet (`neak_jarobeteg_intezmenyek.xlsx`). A zárt intézményi praxisok (pl. rendőrség, TEK, NAV) ki vannak zárva kamerahelyszínként, de betegeik beleszámítanak az igénybe.
4. **OpenStreetMap (Nominatim & Overpass)** — rendelők geokódolása (GPS-koordináták), valamint település- és kerülethatárok.
5. **OSRM (Open Source Routing Machine)** — valós közúti autós menetidő-mátrix minden lakóhely és lehetséges kamerahelyszín között (`data/travel_minutes.json`).
6. **DIGI4Care hazai pilot arányai** — szűrési kimenetelek (68,4% negatív, 14,3% pozitív, 17,4% nem értékelhető).

---

## Hogyan működik a módszer és az optimalizációs algoritmus?

A modell **Pythonban** van írva (`model/model.py`), és 5 érthető lépésben választja ki a hálózatot:

1. **Régiós arányosítás (Hamilton-módszer):** A 10 háziorvosi és 10 szakrendelői kamerát a cukorbetegek száma arányában osztja szét Budapest (6+6 = 12 kamera) és Pest megye (4+4 = 8 kamera) között.
2. **Helyszínek pontozása (0–100 pont):** Minden háziorvosi rendelőt 5 szempont súlyozott összege alapján értékel:
   - **Igény (30%):** hány cukorbeteg él 15 percen belül,
   - **Elérhetőség (20%):** átlagos utazási idő 30 percen belül + közlekedési csomópont jelleg,
   - **Praxisméret (20%):** aktív praxisok száma és ellátott felnőtt létszám,
   - **Orvos életkora (15%):** fiatalabb orvosnál nagyobb a várható csatlakozási hajlandóság (ha nincs megadva, semleges 0,5),
   - **Felkészültség (15%):** helyben lévő diabetológia/szemészet, korábbi pilot-tapasztalat, praxisközösség, szervezettség (üres praxis esetén levonás).
3. **Betegválasztási és kapacitásmodell (Huff-féle gravitációs modell):** A betegek nem csak a legközelebbi kamerát nézik, hanem az utazási idő és a helyszín minősége alapján választanak. 10 perc alatt nincs „utazási büntetés”, utána **minden további 15 perc felezi a részvételi hajlandóságot** (`half_life = 15`). Egy kamera évente legfeljebb **3 500 szűrést** tud elvégezni (`capacity = 3500`). Településenként / kerületenként legfeljebb 1 kamera kerülhet ki, és két kamera nem lehet 3 percnél közelebb egymáshoz.
4. **Hálózatoptimalizálás (mohó + lokális csere algoritmus):**
   - Először **mohó (greedy) lépésekkel** egyesével hozzáadja a mindig legtöbb extra értéket (szűrt beteg + hozzáférés − budapesti terhelés-egyenlőtlenség) hozó helyszínt, amíg megvan a 20 kamera.
   - Utána **1-csere (local search / swap) finomítással** addig cserélget egyes helyszíneket jobb alternatívákra, amíg a hálózat összértéke már nem növelhető.
5. **Tartalék helyszínek és visszautasítás-szimuláció (Monte Carlo):** Mivel a valóságban nem minden praxis mond igent, minden háziorvosi kamerához kiválaszt **3 tartalék rendelőt** 20 percen belül (a visszanyert érték és az elfogadási esély szorzata alapján), majd **20 000 Monte Carlo szimulációval** kiszámolja, mekkora eséllyel töltődik fel a hálózat (jelenleg ~9,34/10 háziorvosi hely és ~97,6% megőrzött érték).

---

## Hogyan tudod módosítani a modellt?

### 1. Kódolás nélkül — közvetlenül az Excelben (orvos életkorok, helyszíni infók)
1. Nyisd meg az **`output/Pest_DR_pilot_sites.xlsx`** fájlt.
2. A **`GP sites – Budapest`** és **`GP sites – Pest`** munkalapokon írd be az **M oszlopba (sárga)** a vezető orvos életkorát, az **N–R oszlopokban** pedig javítsd az `1/0` jelzőket (helyi diabetológia, szemészet, pilot, praxisközösség, többpraxisos szolgáltató).
3. A pontszám, rangsor és csatlakozási esély **azonnal frissül az Excelben**.
4. Ha a hálózatot is újra szeretnéd optimalizálni az új adatokkal, futtasd az alábbi parancsot (a program visszaolvassa az Excel M–R oszlopait).

### 2. Paraméterek módosítása a kódban (`model/model.py`)
A **`model/model.py`** fájl tetején a `PARAMS = { ... }` blokkban minden fontos paraméter egy helyen átírható:
- **`k_gp`, `k_spec`** — hány háziorvosi és hány szakrendelői kamera legyen (alapból 10 és 10).
- **`capacity`** — egy kamera éves kapacitása (alapból 3500 szűrés/év).
- **`uptake`** — várható részvételi arány (alapból `0.60`, azaz 60%).
- **`t_free`, `half_life`** — utazási idő érzékenysége (10 perc ingyen, 15 percenként feleződik).
- **`weights`** — az 5 pontozási szempont súlyai (összegük legyen `1.0`).
- **`max_per_settlement`, `min_gap`** — max. kamera településenként/kerületenként és minimum perc két kamera között.
- **`replace`** — kézi felülbírálás, ha egy kiválasztott helyszínt emberi döntéssel másikra cserélünk (pl. `{"BGP063": "BGP054"}`).
- **`CLOSED_GP`** — kizárt, zárt intézményi praxisok szűrője.

### 3. Újrafuttatás (ha módosítottál az Excelben vagy a `model.py`-ban)
Telepítsd egyszer a Python csomagokat (Python 3.10+ javasolt):
```bash
pip install -r requirements.txt
```
Majd futtasd a teljes frissítést (pár másodperc alatt újragenerálja az Excelt és a HTML térképeket):
```bash
python model/model.py && python model/build_excel.py && python model/build_viz_data.py && python model/build_pages.py && python model/build_institutions_xlsx.py
```

---

## Mappaszerkezet
- `model/` — Python optimalizáló, Excel- és térképgeneráló szkriptek + HTML sablonok (`templates/`).
- `data/` — Előfeldolgozott nyilvános KSH, NEAK, OpenStreetMap és OSRM menetidő-adatok.
- `output/` — Kész Excel munkafüzetek, JSON eredmények és interaktív HTML térképek.
