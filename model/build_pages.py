"""Inline output/viz_data.json into the map and flow page templates -> output/*.html"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PER = 20  # patients per animated dot in the flow page
data = (ROOT / "output" / "viz_data.json").read_text()
json.loads(data)  # validate
safe = data.replace("</", "<\\/")
for tpl, out in [("map.html", "Pest_DR_pilot_map.html"), ("flow.html", "Pest_DR_patient_flow.html")]:
    html = (ROOT / "model" / "templates" / tpl).read_text().replace("__PER__", str(PER)).replace("__DATA__", safe)
    (ROOT / "output" / out).write_text(html)
    print(out, round(len(html.encode()) / 1024), "KB")
