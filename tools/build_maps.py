#!/usr/bin/env python3
"""Build the dungeon map data and textures.

    python3 tools/build_maps.py

- Old dungeons: the classic dungeon map tiles that still ship in the WoW Forever client
  (tools/dungeon_maps.json). The addon only refers to them by file ID; nothing is copied.
- New Forever dungeons: Santiago Reyes's maps (tools/art/santiago/*.webp), used with his
  permission, watermark kept. Converted to BLP textures in BeestersDungeonMaps/Media/Maps.
- Boss positions: the retail Dungeon Journal's positions on those same maps
  (tools/journal_positions.json), plus Cataclysm Classic's journal for the original bosses of
  dungeons that were rebuilt later (tools/journal_positions_cata.json, made by
  tools/fetch_cata_positions.py), plus Wowhead's map coordinates for a few more
  (tools/wowhead_positions.json), and positions players placed in game
  (tools/placed_positions.json), plus boss spawn points from the CMaNGOS Classic database
  projected with Blizzard's UiMapAssignment table (tools/spawn_positions.json).
  Matched to the game's own boss list in the addon.

Writes BeestersDungeonMaps/Data/Maps.lua.
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blp import save_blp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ADDON = ROOT / "BeestersDungeonMaps"
ART = ROOT / "tools" / "art" / "santiago"
EXTRA_ART = ROOT / "tools" / "art" / "extra"
MEDIA = ADDON / "Media" / "Maps"

# Santiago's maps: instance key -> floor names, in floor order (file <key><n>.webp).
SANTIAGO = {
    "hot": ["Hall of Thanes"],
    "rol": ["Ruins of Lordaeron"],
    "exc": ["Excavation Site: Wetlands"],
    "dal": ["City of Dalaran", "The Underbelly"],
    "drowned": ["The Drowned City", "Atal'byzal"],
    "kroldok": ["Krol'dok Stronghold"],
    "alcaz": ["Main Unit", "Maximum Security Unit"],
    "shaper": ["Shaper's Terrace"],
    "blackmaw": ["Blackmaw Hold", "Festering Grotto", "Depths of the Fallen Grove", "Depths of the Elders",
                 "Depths of the Burrow", "Depths of Forbidden Magic"],
    "hyjal": ["Hyjal Summit", "The Undergrove", "Emerald Antechamber", "Dreambound Pinnacle"],
    "barrow": ["The Barrow Deeps", "Vor'danaar Prison", "The Shadow Expanse"],
}

# Extra levels for classic dungeons whose game map leaves part of the dungeon out, drawn for the
# addon (tools/art/extra/<key><n>.png): instance key -> [(floor number, name), ...]. Added after
# the game's own levels; the addon only shows them when picked from the floor menu.
EXTRA_FLOORS = {
    "st": [(2, "Lower Level", "This map was made with AI and may contain errors.\n"
                              "The numbers show the order in which to activate the statues.")],
}


def lua_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def build_santiago():
    """Each map becomes two textures: 1024x1024 (left) and 512x1024 (right), shown as 1536x1024."""
    MEDIA.mkdir(parents=True, exist_ok=True)
    maps = {}
    for key, names in SANTIAGO.items():
        floors = []
        for n, name in enumerate(names, 1):
            src = ART / f"{key}{n}.webp"
            if not src.exists():
                print(f"missing {src}, skipped")
                continue
            img = Image.open(src).convert("RGB").resize((1536, 1024), Image.LANCZOS)
            save_blp(img.crop((0, 0, 1024, 1024)), MEDIA / f"{key}{n}a.blp")
            save_blp(img.crop((1024, 0, 1536, 1024)), MEDIA / f"{key}{n}b.blp")
            floors.append(name)
        maps[key] = floors
    return maps


def main():
    tiles = json.loads((ROOT / "tools" / "dungeon_maps.json").read_text(encoding="utf-8"))
    journal = json.loads((ROOT / "tools" / "journal_positions.json").read_text(encoding="utf-8"))["bosses"]
    # Cataclysm's journal fills in the original bosses of dungeons that were rebuilt later.
    def norm(name):
        return "".join(ch for ch in name.lower() if ch.isalpha())

    for extra in ("journal_positions_cata.json", "wowhead_positions.json", "placed_positions.json", "spawn_positions.json"):
        extra_file = ROOT / "tools" / extra
        if not extra_file.exists():
            continue
        known = {(b[0].split("|")[0], norm(b[2])) for b in journal}
        known |= {(b[0].split("|")[0], b[1]) for b in journal if b[1]}
        for b in json.loads(extra_file.read_text(encoding="utf-8"))["bosses"]:
            dungeon = b[0].split("|")[0]
            if extra == "placed_positions.json":
                # Placed by hand in game: wins over the journal (Pusillin: where you fight him,
                # not where he stands before he runs off).
                journal[:] = [j for j in journal if not (j[0].split("|")[0] == dungeon and norm(j[2]) == norm(b[2]))]
                journal.append(b)
            elif (dungeon, norm(b[2])) not in known and (dungeon, b[1]) not in known:
                journal.append(b)
    santiago = build_santiago()
    extra = {}
    for key, floors in EXTRA_FLOORS.items():
        for n, name, note in floors:
            img = Image.open(EXTRA_ART / f"{key}{n}.png").convert("RGB").resize((1536, 1024), Image.LANCZOS)
            save_blp(img.crop((0, 0, 1024, 1024)), MEDIA / f"{key}{n}a.blp")
            save_blp(img.crop((1024, 0, 1536, 1024)), MEDIA / f"{key}{n}b.blp")
            extra.setdefault(key, []).append((n, name, note))

    # Which instance key and floor does each journal map floor belong to?
    # A floor can belong to two wings (Blackrock Spire's Hall of Blackhand level: Lower's last
    # boss and Upper's first), so each floor lists all its owners.
    floor_owner = {}
    wing_bases = {base for base, _ in tiles["wings"].values()}
    for key in tiles["maps"]:
        if key in wing_bases:
            continue
        for n in range(1, len(tiles["maps"][key]) + 1):
            floor_owner[f"{key}|{n}"] = [(key, n)]
    for wing, (base, wing_floors) in tiles["wings"].items():
        for i, n in enumerate(wing_floors, 1):
            floor_owner.setdefault(f"{base}|{n}", []).append((wing, i))
    # Santiago Reyes's maps (positions for these come from players placing bosses in game).
    for key, names in santiago.items():
        for n in range(1, len(names) + 1):
            floor_owner.setdefault(f"{key}|{n}", [(key, n)])
    for key, floors in extra.items():
        for n, _, _ in floors:
            floor_owner.setdefault(f"{key}|{n}", [(key, n)])

    lines = [
        "-- AUTO GENERATED by tools/build_maps.py. Do not edit by hand.",
        "-- Old dungeons: the classic dungeon map tiles that still ship in the WoW Forever client (file IDs).",
        "-- New dungeons: maps by Santiago Reyes, used with permission.",
        "-- Boss positions: the retail Dungeon Journal's positions on the same maps.",
        "local _, ns = ...",
        "",
        "-- [instanceKey] = { floors = { { tiles = {12 file IDs} } or { texture = path, name = ... } }, artist = ... }",
        "ns.DungeonMaps = {",
    ]

    def tile_floors(key, floor_numbers=None):
        floors = tiles["maps"][key]
        picked = [floors[n - 1] for n in floor_numbers] if floor_numbers else floors
        return ", ".join("{ tiles = {" + ",".join(map(str, f)) + "} }" for f in picked)

    for key in sorted(tiles["maps"]):
        if key in wing_bases:
            continue
        parts = [tile_floors(key)]
        for n, name, note in extra.get(key, []):
            tex = f"Interface\\\\AddOns\\\\BeestersDungeonMaps\\\\Media\\\\Maps\\\\{key}{n}"
            parts.append(f'{{ texture = "{tex}", name = {lua_str(name)}, note = {lua_str(note)}, manual = true }}')
        lines.append(f"    [{lua_str(key)}] = {{ floors = {{ {', '.join(parts)} }} }},")
    for wing, (base, wing_floors) in sorted(tiles["wings"].items()):
        lines.append(f"    [{lua_str(wing)}] = {{ floors = {{ {tile_floors(base, wing_floors)} }} }},")
    for key, names in sorted(santiago.items()):
        parts = []
        for n, name in enumerate(names, 1):
            tex = f"Interface\\\\AddOns\\\\BeestersDungeonMaps\\\\Media\\\\Maps\\\\{key}{n}"
            parts.append(f'{{ texture = "{tex}", name = {lua_str(name)} }}')
        lines.append(f'    [{lua_str(key)}] = {{ floors = {{ {", ".join(parts)} }}, artist = "Santiago Reyes" }},')
    lines.append("}")
    lines.append("")
    # Where a boss starts out before you fight it elsewhere (tools/placed_positions.json, "starts").
    starts = json.loads((ROOT / "tools" / "placed_positions.json").read_text(encoding="utf-8")).get("starts", [])
    lines.append("-- [instanceKey] = { { floor, x, y, name, text }, ... }: where a boss starts before you fight it elsewhere")
    lines.append("ns.BossStarts = {")
    start_by_key = {}
    for floor_key, name, x, y, text in starts:
        for key, floor in floor_owner.get(floor_key, []):
            start_by_key.setdefault(key, []).append(f"{{{floor},{x},{y},{lua_str(name)},{lua_str(text)}}}")
    for key in sorted(start_by_key):
        lines.append(f"    [{lua_str(key)}] = {{ {', '.join(start_by_key[key])} }},")
    lines.append("}")
    lines.append("")
    lines.append("-- [instanceKey] = { { floor, x, y, encounterID, name }, ... }")
    lines.append("ns.BossPositions = {")
    by_key = {}
    for floor_key, enc, name, x, y in journal:
        for key, floor in floor_owner.get(floor_key, []):
            by_key.setdefault(key, []).append(f"{{{floor},{x},{y},{enc},{lua_str(name)}}}")
    for key in sorted(by_key):
        lines.append(f"    [{lua_str(key)}] = {{ {', '.join(by_key[key])} }},")
    lines.append("}")
    lines.append("")
    lines.append("-- [instance map ID from GetInstanceInfo()] = instanceKey (Dire Maul: all wings share one ID)")
    lines.append("ns.InstanceByMap = {")
    instances = json.loads((ROOT / "tools" / "instances.json").read_text(encoding="utf-8"))["instances"]
    seen = {}
    for info in instances.values():
        if info.get("map") and info["map"] not in seen:
            seen[info["map"]] = info["key"]
    for map_id, key in sorted(seen.items()):
        lines.append(f"    [{map_id}] = {lua_str(key)},")
    lines.append("}")
    (ADDON / "Data" / "Maps.lua").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Maps: {len(tiles['maps']) - len(wing_bases) + len(tiles['wings'])} classic, {len(santiago)} by Santiago Reyes; "
          f"boss positions for {len(by_key)} instances")


if __name__ == "__main__":
    main()
