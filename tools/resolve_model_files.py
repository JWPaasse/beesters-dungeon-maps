#!/usr/bin/env python3
"""Pictures for the bosses new in WoW Forever, from the model files noted in game.

    python3 tools/resolve_model_files.py            (all noted bosses)
    python3 tools/resolve_model_files.py 123137     (only show what one model file leads to)

tools/learned_model_files.json holds, per boss creature ("enc:<encounterID>" for bosses without a
known creature, such as the new raids'), the model file the game drew when a
player pulled it (the addon notes these as modelFiles in its settings). The WoW Forever client's
own tables (CreatureModelData, CreatureDisplayInfo, via wago.tools) lead from that file to the
creature display ID the addon needs for the picture. A model often has several skins; the newest
(highest) display ID is taken, as the bosses new in Forever have new ones. "displays" in
tools/learned_model_files.json picks one by hand where that guess is wrong. Writes tools/learned_models.json and the pictures block in Data/Bosses.lua.
"""
import csv
import io
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ROOT / "tools" / "learned_model_files.json"
LEARNED = ROOT / "tools" / "learned_models.json"
MODELS = ROOT / "tools" / "boss_models.json"
WAGO = "https://wago.tools"
sys.path.insert(0, str(ROOT / "tools"))
from build_boss_models import write_block  # noqa: E402


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "BeestersDungeonMaps data build"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read().decode("utf-8")


def table(name, build):
    return list(csv.DictReader(io.StringIO(fetch(f"{WAGO}/db2/{name}/csv?build={build}"))))


def as_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def main():
    show_only = sys.argv[1:] and {f"file {a}": int(a) for a in sys.argv[1:]}
    wanted = show_only or json.loads(FILES.read_text(encoding="utf-8"))["files"]
    build = json.loads(fetch(WAGO + "/api/builds"))["wowf"][0]["version"]
    model_data = table("CreatureModelData", build)
    display = table("CreatureDisplayInfo", build)
    print(f"CreatureModelData {len(model_data)} rows, CreatureDisplayInfo {len(display)} rows ({build})")
    models_of_file = {}
    for r in model_data:
        models_of_file.setdefault(as_int(r.get("FileDataID")), set()).add(as_int(r.get("ID")))
    displays_of_model = {}
    for r in display:
        displays_of_model.setdefault(as_int(r.get("ModelID")), []).append(as_int(r.get("ID")))
    if show_only:
        for name, file_id in show_only.items():
            for m in sorted(models_of_file.get(file_id, ())):
                print(f"  {name}: CreatureModelData {m} -> displays {sorted(displays_of_model.get(m, []))}")
        return
    learned = dict(json.loads(FILES.read_text(encoding="utf-8")).get("displays", {}))
    for npc, file_id in wanted.items():
        if npc in learned:
            continue
        ids = sorted(d for m in models_of_file.get(int(file_id), ()) for d in displays_of_model.get(m, ()) if d)
        print(f"  {npc}: model file {file_id} -> displays {ids[:8]}{' ...' if len(ids) > 8 else ''}")
        if ids:
            learned[npc] = ids[-1]
    LEARNED.write_text(json.dumps({"_source": f"Display IDs for the model files noted in game (tools/learned_model_files.json), "
                                              f"from the WoW Forever client's CreatureModelData and CreatureDisplayInfo, build {build} (wago.tools).",
                                   "models": learned}, indent=1) + "\n", encoding="utf-8")
    write_block(json.loads(MODELS.read_text(encoding="utf-8"))["models"])
    print(f"Pictures for {len(learned)} of {len(wanted)} bosses")


if __name__ == "__main__":
    main()
