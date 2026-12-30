"""Render the held readiness map from reconciled national status rows."""
import csv
import fcntl
import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import geopandas as gp
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent
SINGLE = set("AK DE ND SD VT WY".split())
BOUNDARY = ROOT / "figures/boundaries/cb_2024_us_state_20m.zip"
COLORS = {"2/6": "#b8ded4", "3/6": "#428c80", "4/6": "#296c64",
          "5/6": "#164840", "6/6": "#542876", "Single-district": "#bebfc4"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def publish(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fp:
        fp.write(data)
    os.replace(fp.name, path)


def tier_label(row):
    for label in ("frozen", "infeasible", "stalled", "did not converge"):
        if re.search(r"\b" + label + r"\b", row["status"].lower()):
            return label.capitalize()
    return "—"


def build(day, states, rows):
    lines = ["# State readiness", "", day + " · Source: [status.csv](status.csv)", "",
             "One point each for the two data gates, a national baseline freeze, each frozen or terminally labeled constrained tier, and verified all-tier results. Legacy evidence earns no points. A dash indicates an open step. Single-district states are outside the study.", "",
             "| State | Code | Electoral gate | Geography gate | Baseline frozen | Compactness frozen or labeled | County tier frozen or labeled | All-tier results computed | Score |",
             "|---|---|---|---|---|---|---|---|---|"]
    for state in states.itertuples():
        s = state.STUSPS
        if s in SINGLE:
            cells = ["N/A"] * 6 + ["Single-district"]
        else:
            b, k, c = [rows[s, tier] for tier in ("baseline", "compactness", "counties")]
            assert b["electoral_gate"] == "pass" and b["geography_gate"].startswith("pass")
            results = all(r["enacted_results"] and (ROOT / r["enacted_results"].split("#")[0]).is_file()
                          for r in (b, k, c))
            cells = ["Pass", "Pass", "Frozen" if tier_label(b) == "Frozen" else "—",
                     tier_label(k), tier_label(c), "Complete" if results else "—"]
            cells.append(f"{sum(v != '—' for v in cells)}/6")
        lines.append("| " + " | ".join([state.NAME, s, *cells]) + " |")
    return "\n".join(lines) + "\n"


def render(states, day, frozen, output):
    counts = Counter(states.score)
    for face in ("Arial.ttf", "Arial Bold.ttf"):
        font_manager.fontManager.addfont("/System/Library/Fonts/Supplemental/" + face)
    plt.rcParams.update({"font.family": "Arial", "text.color": "#20252B"})
    fig = plt.figure(figsize=(12, 6.27), dpi=100, facecolor="white")
    fig.text(.043, .95, "All 44 multi-district states passed both data checks",
             fontsize=24, weight="bold", va="top")
    fig.text(.044, .86, f"{frozen} states have frozen their baseline simulations. "
             f"All six steps are complete in {counts['6/6']} " +
             ("state." if counts["6/6"] == 1 else "states."), fontsize=14, va="top")
    for subset, box, crs in [
        (states[~states.STUSPS.isin(["AK", "HI"])], [.04, .136, .68, .669], 5070),
        (states[states.STUSPS == "AK"], [.045, .116, .104, .16], 3338),
        (states[states.STUSPS == "HI"], [.157, .12, .078, .075], 3759)]:
        ax = fig.add_axes(box)
        subset.to_crs(crs).plot(ax=ax, color=subset.score.map(COLORS), edgecolor="white", linewidth=.8)
        ax.set_axis_off()
    fig.text(.728, .70, "Steps completed", fontsize=14, weight="bold")
    for j, key in enumerate(k for k in ("6/6", "5/6", "4/6", "3/6", "2/6", "Single-district") if counts[k]):
        y = .61 - .086 * j
        fig.add_artist(plt.Rectangle((.728, y - .013), .02, .03, transform=fig.transFigure, color=COLORS[key]))
        fig.text(.76, y, key[0] + " of 6" if "/" in key else "Single district", va="center", size=14)
        fig.text(.945, y, str(counts[key]), ha="right", va="center", weight="bold", size=14)
    fig.text(.043, .035, "Source: status.csv  ·  " + day, fontsize=9.5)
    fig.text(.957, .035, "Bina Bakhramova, Northeastern University", ha="right", fontsize=9.5)
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as fp:
        fig.savefig(fp, format="png", dpi=100)
    os.replace(fp.name, output)
    plt.close(fig)
    print(day, counts, frozen, "frozen baselines")


def main():
    day = datetime.now(ZoneInfo("America/New_York")).strftime("%B %d, %Y")
    provenance = ROOT / "figures/linkedin-provenance.json"
    states = gp.read_file(BOUNDARY)
    with (ROOT / "pilot-report.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        meta = json.loads(provenance.read_text())
        assert digest(BOUNDARY) == meta["public_boundaries"][2]["sha256"]
        table, ready = ROOT / "status.csv", ROOT / "READINESS.md"
        with table.open() as stream:
            rows = {(r["state"], r["tier"]): r for r in csv.DictReader(stream)}
        states = states[states.STUSPS.isin(SINGLE | {s for s, t in rows})].sort_values("NAME").copy()
        assert len(states) == 50 and len(rows) == 132
        publish(ready, build(day, states, rows).encode())
        scores = {line.split("|")[2].strip(): line.split("|")[-2].strip()
                  for line in ready.read_text().splitlines() if re.search(r"\| [A-Z]{2} \|", line)}
        assert len(scores) == 50 and set(scores.values()) <= COLORS.keys()
        states["score"] = states.STUSPS.map(scores)
        frozen = sum(t == "baseline" and tier_label(r) == "Frozen" for (s, t), r in rows.items())
        key = "held/04-state-readiness.png"
        output = ROOT / "figures/linkedin" / key
        render(states, day, frozen, output)
        for path in (table, ready):
            meta["analysis_inputs"][str(path.relative_to(ROOT.parent))] = digest(path)
        meta["figures"][key] = digest(output)
        meta["readiness"] = day + " national protocol only. Legacy freezes excluded."
        publish(provenance, (json.dumps(meta, indent=2) + "\n").encode())


if __name__ == "__main__":
    main()
