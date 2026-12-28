#!/usr/bin/env python3
"""Creature IDs and models for bosses that have no picture yet, from the WoW Forever client.

    python3 tools/fetch_game_creatures.py

The bosses new in WoW Forever's raids aren't in QuestieDB or CMaNGOS. The client's own Creature
table (via wago.tools) has every creature with its name and models. For each boss in
Data/Bosses.lua without a picture (and each named member of a group encounter, such as
"Ravus and Darlissa"), this looks up the creature by name and notes its ID and display ID.
Writes tools/game_creatures.json; tools/build_bosses.py uses it. Runs in CI (model-files.yml):
the sandbox can't reach wago.tools.
"""
import csv
import io
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOSSES = ROOT / "BeestersDungeonMaps" / "Data" / "Bosses.lua"
OUT = ROOT / "tools" / "game_creatures.json"
WAGO = "https://wago.tools"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "BeestersDungeonMaps data build"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return r.read().decode("utf-8")


def as_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def norm(name):
    return "".join(ch for ch in name.lower() if ch.isalpha())


def members(name):
    """A group encounter's creatures: 'Ravus and Darlissa', 'Sylvestris and Stormwraith'."""
    parts = re.split(r"\s+and\s+|\s*&\s*|\s*/\s*", name)
    return [p.strip() for p in parts if p.strip()] if len(parts) > 1 else []


def wanted_names():
    text = BOSSES.read_text(encoding="utf-8")
    models = set(re.findall(r"^    \[(\d+)\] = \d+,", text.split("ns.BossModels = {", 1)[1].split("\n}", 1)[0], re.M)) \
        if "ns.BossModels = {" in text else set()
    names = set()
    block = text.split("ns.Bosses = {", 1)[1].split("\n}", 1)[0] if "ns.Bosses = {" in text else text
    for name, npc in re.findall(r'\{\d+,"((?:[^"\\]|\\.)*)",(nil|\d+),', block):
        if npc == "nil" or npc not in models:
            names.add(name.replace('\\"', '"'))
            names.update(members(name))
    return names


def main():
    build = json.loads(fetch(WAGO + "/api/builds"))["wowf"][0]["version"]
    rows = list(csv.DictReader(io.StringIO(fetch(f"{WAGO}/db2/Creature/csv?build={build}"))))
    if not rows:
        sys.exit("Creature table is empty")
    cols = list(rows[0].keys())
    print(f"Creature: {len(rows)} rows; columns {cols}")
    name_col = next(c for c in ("Name_lang", "Name") if c in cols)
    display_cols = [c for c in cols if re.match(r"^DisplayID(_?\[?\d\]?)?$", c)]
    by_name = {}
    for r in rows:
        by_name.setdefault(norm(r.get(name_col) or ""), []).append(r)
    found, missing = {}, []
    for name in sorted(wanted_names()):
        hits = [r for r in by_name.get(norm(name), []) if any(as_int(r.get(c)) for c in display_cols)]
        if not hits:
            missing.append(name)
            continue
        # Several creatures of one name: the newest (highest ID), as the raid bosses are new.
        r = max(hits, key=lambda r: as_int(r.get("ID")) or 0)
        display = next(as_int(r.get(c)) for c in display_cols if as_int(r.get(c)))
        found[name] = {"id": as_int(r.get("ID")), "display": display}
        print(f"  {name}: creature {found[name]['id']}, display {display}" + (f" ({len(hits)} of that name)" if len(hits) > 1 else ""))
    print("Not found:", ", ".join(missing) or "none")
    OUT.write_text(json.dumps({"_source": f"WoW Forever client's Creature table, build {build} (wago.tools)",
                               "creatures": found, "notFound": missing}, indent=1, ensure_ascii=False) + "\n",
                   encoding="utf-8")


if __name__ == "__main__":
    main()
