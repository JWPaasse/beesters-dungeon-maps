#!/usr/bin/env python3
"""Build BeestersDungeonMaps/Data/Quests.lua from QuestieDB's corrected Forever data.

Usage:
    python3 tools/build_quests.py /path/to/QuestieDB

Uses QuestieDB's own loader (generator/flavor.lua) so every Forever correction is applied,
exactly as Questie sees the data in the game. Requirements WoW Forever added that QuestieDB
doesn't have yet come from tools/quest_prereqs.json. Requires: pip install lupa
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from lupa import lua51

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "BeestersDungeonMaps" / "Data" / "Quests.lua"
sys.path.insert(0, str(ROOT / "tools"))
from build_data import lua_str, parse_area_to_uimap, parse_dungeons  # noqa: E402

# QuestieDB quest field numbers (see data/Forever/foreverQuestDB.lua, questKeys)
Q_NAME, Q_STARTED_BY, Q_FINISHED_BY, Q_REQ_LEVEL, Q_LEVEL, Q_RACES, Q_CLASSES = 1, 2, 3, 4, 5, 6, 7
Q_OBJ_TEXT, Q_OBJECTIVES, Q_SOURCE_ITEM, Q_PRE_GROUP, Q_PRE_SINGLE = 8, 10, 11, 12, 13
Q_REQ_MIN_REP = 19
Q_EXCLUSIVE_TO = 16
Q_ZONE, Q_REQ_SOURCE_ITEMS, Q_NEXT_IN_CHAIN, Q_SPECIAL_FLAGS, Q_BREADCRUMB_FOR = 17, 21, 22, 24, 27
N_NAME, N_MIN_LEVEL, N_MAX_LEVEL, N_RANK, N_SPAWNS, N_ZONE, N_SUBNAME = 1, 4, 5, 6, 7, 9, 14
O_NAME, O_SPAWNS = 1, 4
I_NAME, I_NPC_DROPS, I_OBJECT_DROPS, I_START_QUEST, I_QUEST_REWARDS = 1, 2, 3, 5, 6

# Dire Maul quests are filed under the whole of Dire Maul (2557), not a wing.
EXTRA_QUEST_AREAS = {"dme": [2557], "dmn": [2557], "dmw": [2557],
                     # QuestieDB files the Ruins of Lordaeron quests under the outdoor subzone of
                     # that name (153) since December 2026; only these quests use it.
                     "rol": [153]}
# Wings with one quest area between them, split by their bosses (tools/boss_lists.json) and names.
SPLIT_WINGS = {"lbrs": "lower-blackrock-spire", "ubrs": "upper-blackrock-spire"}
# Quests that name no boss, by where they're done (classic quest guides): the worg pups, spider
# eggs and Bijou in Lower; the Rookery eggs and Valthalak's summoning in Upper.
SPLIT_QUESTS = {
    "lbrs": ["Kibler's Exotic Pets", "Doomrigger's Clasp", "Delivery to Ridgewell",
             "En-Ay-Es-Tee-Why", "Mother's Milk", "Operative Bijou", "Bijou's Belongings",
             "Bijou's Reconnaissance Report", "Message to Maxwell", "General Drakkisath's Command",
             "Blackhand's Command", "Seal of Ascension", "Blood and Thunder", "The Final Tablets"],
    "ubrs": ["Egg Freezing", "Egg Collection", "The Matron Protectorate", "Mea Culpa, Lord Valthalak",
             "Pip Quickwit, At Your Service!", "Oculus Illusions", "The Darkstone Tablet", "Hot Fiery Death"],
    "none": [],  # filed under Blackrock Spire, but not done there
}
SPLIT_WORDS = {"lbrs": ["lower blackrock spire", "lower blackrock"], "ubrs": ["upper blackrock spire", "upper blackrock"]}


def to_py(value):
    """Lua table -> Python list/dict (recursive)."""
    if lua51.lua_type(value) != "table":
        return value
    items = list(value.items())
    keys = [k for k, _ in items]
    if keys and all(isinstance(k, int) for k in keys) and sorted(keys) == list(range(1, len(keys) + 1)):
        return [to_py(v) for _, v in sorted(items)]
    return {k: to_py(v) for k, v in items}


def field(entity, index):
    if entity is None:
        return None
    if isinstance(entity, list):
        return entity[index - 1] if index <= len(entity) else None
    return entity.get(index)


def ids(value):
    if not value:
        return []
    if isinstance(value, dict):
        value = [v for _, v in sorted(value.items())]
    return [v for v in value if isinstance(v, int)]


def one_or_ids(value):
    return [value] if isinstance(value, int) and value else ids(value)


def load_questiedb(qdb):
    lua = lua51.LuaRuntime(unpack_returned_tuples=True)
    old = os.getcwd()
    os.chdir(qdb)
    try:
        lua.execute(
            """
            local config = dofile("src/config.lua")
            local loader = dofile("generator/flavor.lua")
            local flavor
            for _, f in ipairs(config.flavors) do if f.name == "Forever" then flavor = f end end
            DB = loader.load(flavor, { Quest = true, Npc = true, Item = true, Object = true }, true)
            local masks = LibQuestieDB and LibQuestieDB.Enum and LibQuestieDB.Enum.factionRaceMasks
            """
        )
    finally:
        os.chdir(old)
    return lua


# New dungeons QuestieDB doesn't file quests under yet (instances.json, findQuests).
NEW_QUEST_MIN_ID = 90000  # quests new in WoW Forever
LINK_SPAN = 5             # a follow-up sits within a few quest IDs of the quest before it
RETURN_TO = re.compile(r"^(?:Return|Report back|Report|Go back|Bring [^.]*?) to ([A-Z][^.,]*?)(?: in | at |\.|$)")
HORDE, ALLIANCE = 8589934770, 4294967373


def find_new_dungeon_quests(quests_lua, npcs_lua, curated):
    """Quests of the dungeons marked findQuests, and the chain links QuestieDB's own data shows.
    A quest belongs to such a dungeon when its objective names the dungeon or one of its bosses.
    Quest B follows quest A (same faction, B a few IDs after A, B without a requirement of its own)
    when B starts at the NPC A sends you to (A ends somewhere else than it starts), or when B
    has no quest giver and says "Return to <NPC>" for A's NPC. Returns ({key: [questIDs]}, {B: A})."""
    def side(mask):
        if not mask:
            return None
        if mask == HORDE or (mask & HORDE and not mask & ALLIANCE):
            return "H"
        if mask == ALLIANCE or (mask & ALLIANCE and not mask & HORDE):
            return "A"
        return None

    def npc_name(nid):
        e = npcs_lua[nid]
        return e[N_NAME] if e is not None else None

    info = {}
    for qid, entity in quests_lua.items():
        if qid < NEW_QUEST_MIN_ID:
            continue
        q = to_py(entity)
        text = field(q, Q_OBJ_TEXT)
        text = " ".join(t for t in text if isinstance(t, str)) if isinstance(text, list) else (text or "")
        started, finished = field(q, Q_STARTED_BY) or [], field(q, Q_FINISHED_BY) or []
        info[qid] = {"text": text, "side": side(field(q, Q_RACES)),
                     "start": set(ids(field(started, 1))), "end": set(ids(field(finished, 1))),
                     "pre": ids(field(q, Q_PRE_SINGLE)) + ids(field(q, Q_PRE_GROUP))}

    def follows(a, b):
        A, B = info.get(a), info.get(b)
        if not A or not B or B["pre"] or not (a < b <= a + LINK_SPAN):
            return False
        if A["side"] and B["side"] and A["side"] != B["side"]:
            return False
        if A["end"] and not A["end"] <= A["start"] and B["start"] & A["end"]:
            return True
        m = RETURN_TO.match(B["text"])
        if m and not B["start"]:
            target = m.group(1).strip()
            return any(n and (n == target or n.split()[-1] == target.split()[-1] and n.split()[0] in target)
                       for n in map(npc_name, A["start"] | A["end"]))
        return False

    found, links = {}, {}
    for info_key in curated.values():
        rule = info_key.get("findQuests")
        if not rule:
            continue
        words = [w.lower() for w in rule.get("words", [])]
        core = {q for q, i in info.items() if any(w in i["text"].lower() for w in words)}
        core |= {q for q in rule.get("quests", []) if q in info}
        found[info_key["key"]] = sorted(core)
        # Walk the chains both ways from the dungeon's quests.
        seen, todo = set(core), list(core)
        while todo:
            q = todo.pop()
            for b in range(q + 1, q + LINK_SPAN + 1):
                if b not in links and follows(q, b):
                    links[b] = q
                    if b not in seen:
                        seen.add(b)
                        todo.append(b)
            for a in range(q - LINK_SPAN, q):
                if q not in links and follows(a, q):
                    links[q] = a
                    if a not in seen:
                        seen.add(a)
                        todo.append(a)
    return found, links


# The Tier 0.5 set upgrade (Dungeon Set 2) is a long chain across all the level 60 dungeons;
# listing it under each of them would bury the dungeon's own quests. These are only shown
# while they're in your quest log (ns.DungeonLogOnlyQuests).
SKIP_INSIDE = {"An Earnest Proposition", "Just Compensation", "Anthion's Parting Words",
               "Saving the Best for Last", "The Instigator's Enchantment"}


# Every boss's creatures (tools/boss_lists.json), for the Tier 0.5 rule below.
BOSS_NPCS = {n for v in json.loads((ROOT / "tools" / "boss_lists.json").read_text(encoding="utf-8"))["journal"].values()
             for _, npc_ids, _ in v for n in npc_ids}


def find_inside_class_quests(quests_lua, npcs_lua, items_lua, objects_lua, area_to_key):
    """Class quests filed under a city or a zone whose work is done inside a dungeon: a creature
    that lives only in dungeons, an item only dungeon creatures or objects drop, or an object that
    stands only in dungeons (the Orb of Soran'ruk, the Sunken Temple class quests).
    Returns ({key: [questIDs]}, {key: [questIDs shown only while in your log]})."""
    def keys_of(spawns):
        sp = to_py(spawns) or {}
        if not isinstance(sp, dict) or not sp:
            return None
        if any(a not in area_to_key for a in sp):
            return False  # also found outside a dungeon
        return {k for a in sp for k in area_to_key[a]}

    def where_entity(table, eid, spawn_field):
        e = table[eid] if eid else None
        return keys_of(e[spawn_field]) if e is not None else None

    out, log_only = {}, {}
    for qid, entity in quests_lua.items():
        if entity[Q_ZONE] in area_to_key:
            continue
        log_only_quest = entity[Q_NAME] in SKIP_INSIDE
        if not entity[Q_CLASSES] and not log_only_quest:
            # Any quest: an item it needs that only a dungeon boss drops (the Felvine Shard from
            # Alzzin the Wildshaper, for Shards of the Felvine), even when the quest asks for
            # something you make from it.
            for item_id in ids(entity[Q_REQ_SOURCE_ITEMS] and to_py(entity[Q_REQ_SOURCE_ITEMS])):
                it = items_lua[item_id]
                if it is None:
                    continue
                npc_src = ids(to_py(it[I_NPC_DROPS]))
                obj_src = ids(to_py(it[I_OBJECT_DROPS]))
                # Dropped by bosses only, or found in an object (the shard Alzzin leaves behind).
                if not (npc_src or obj_src) or len(npc_src) + len(obj_src) > 3 or any(d not in BOSS_NPCS for d in npc_src):
                    continue
                places = [where_entity(npcs_lua, d, N_SPAWNS) for d in npc_src] \
                    + [where_entity(objects_lua, d, O_SPAWNS) for d in obj_src]
                if all(places):
                    for key in set().union(*places):
                        out.setdefault(key, []).append(qid)
            continue
        q = to_py(entity)
        objectives = field(q, Q_OBJECTIVES) or []
        found = set()
        for o in field(objectives, 1) or []:
            found |= where_entity(npcs_lua, field(o, 1), N_SPAWNS) or set()
        for o in field(objectives, 2) or []:
            found |= where_entity(objects_lua, field(o, 1), O_SPAWNS) or set()
        for o in field(objectives, 3) or []:
            it = items_lua[field(o, 1)] if field(o, 1) else None
            if it is None:
                continue
            sources = [(npcs_lua, d, N_SPAWNS) for d in ids(to_py(it[I_NPC_DROPS]))] \
                + [(objects_lua, d, O_SPAWNS) for d in ids(to_py(it[I_OBJECT_DROPS]))]
            if not sources or len(sources) > 8:
                continue
            # Sources without any known spawn (unused or Season of Discovery creatures) don't count.
            places = [p for p in (where_entity(*s) for s in sources) if p is not None]
            if places and all(places):
                where = set().union(*places)
                # Tier 0.5: only an item a boss drops sends you to a dungeon. A Dungeon Set 1
                # piece you bring along drops from trash in several of them: that sends you to
                # none in particular.
                # (Lower and Upper Blackrock Spire share one area: that counts as one place.)
                place_count = len({("brs" if k in SPLIT_WINGS else k) for k in where})
                if log_only_quest and (place_count > 1 or not all(
                        tbl is npcs_lua and d in BOSS_NPCS for tbl, d, _ in sources)):
                    continue
                found |= where
        for key in found:
            (log_only if log_only_quest else out).setdefault(key, []).append(qid)
    return out, log_only


def target_lines(quest_rows, item):
    """Where in the dungeon a quest is done, for the dungeon map: the bosses it has you kill (or
    that drop its item; not items ordinary creatures drop too), and the objects it uses (where the
    Classic database's spawn points land reliably on the map, tools/quest_spots.json)."""
    text = (ROOT / "BeestersDungeonMaps" / "Data" / "Bosses.lua").read_text(encoding="utf-8")
    body = text.split("ns.Bosses = {", 1)[1].split("\n}\n", 1)[0]
    boss_npcs = {key: {int(n) for n in re.findall(r'\{\d+,"(?:[^"\\]|\\.)*",(\d+),', b)}
                 for key, b in re.findall(r'\["(\w+)"\] = \{ (.*?) \},?\n', body + "\n")}
    all_bosses = set().union(*boss_npcs.values()) if boss_npcs else set()
    spots_file = ROOT / "tools" / "quest_spots.json"
    spots = json.loads(spots_file.read_text(encoding="utf-8"))["objects"] if spots_file.exists() else {}
    lines = ["-- Where a quest is done inside the dungeon: [questID] = { [instanceKey] = { {bossNpcID, ...},",
             "--   { {floor, x, y, objectName}, ... } } }", "ns.QuestTargets = {"]
    count = 0
    for qid, r in sorted(quest_rows.items()):
        bosses = set(r["kills"])
        for iid in r["items"]:
            it = item(iid)
            drops = set(ids(field(it, I_NPC_DROPS)))
            if drops & all_bosses and len(drops - all_bosses) < 3:
                bosses |= drops & all_bosses
        objects = set(r["objects"]) | set(r["startObject"]) | set(r["endObject"])
        for iid in r["items"]:
            objects |= set(ids(field(item(iid), I_OBJECT_DROPS)))
        per_key = {}
        for key, npcs in boss_npcs.items():
            hit = sorted(bosses & npcs)
            if hit:
                per_key.setdefault(key, [hit, []])
        for oid in sorted(objects):
            entry = spots.get(str(oid))
            for key, floor, x, y in (entry or {}).get("spots", []):
                per_key.setdefault(key, [[], []])[1].append((floor, x, y, entry["name"]))
        if not per_key:
            continue
        count += 1
        parts = []
        for key, (hit, where) in sorted(per_key.items()):
            spot_txt = ",".join("{%d,%.3f,%.3f,%s}" % (f, x, y, lua_str(n)) for f, x, y, n in where)
            parts.append("[%s]={{%s},{%s}}" % (lua_str(key), ",".join(map(str, hit)), spot_txt))
        lines.append(f"    [{qid}] = {{{','.join(parts)}}},")
    lines.append("}")
    print(f"Quest targets on the dungeon maps: {count} quests")
    return lines


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    qdb = Path(sys.argv[1]).resolve()
    zones = qdb / "support" / "Forever" / "Zones"
    area_to_ui = parse_area_to_uimap(zones / "areaIdToUiMapId.lua")
    dungeons = parse_dungeons(zones / "dungeons.lua")
    curated = json.loads((ROOT / "tools" / "instances.json").read_text(encoding="utf-8"))["instances"]

    lua = load_questiedb(qdb)
    quests_lua = lua.eval("DB.Quest.entities")
    # Requirements and factions WoW Forever added that QuestieDB doesn't have yet (tools/quest_prereqs.json).
    # QuestieDB's own data wins as soon as it has a requirement or a faction for the quest.
    fixes = json.loads((ROOT / "tools" / "quest_prereqs.json").read_text(encoding="utf-8"))["quests"]
    for qid_text, fix in fixes.items():
        entity = quests_lua[int(qid_text)]
        if entity is None:
            continue
        if fix.get("pre") and not ids(to_py(entity[Q_PRE_SINGLE])) and not ids(to_py(entity[Q_PRE_GROUP])):
            entity[Q_PRE_SINGLE] = lua.table(*fix["pre"])
        if fix.get("rep") and not entity[Q_REQ_MIN_REP]:
            entity[Q_REQ_MIN_REP] = lua.table(*fix["rep"])
        if fix.get("faction") and not entity[Q_RACES]:
            entity[Q_RACES] = 4294967373 if fix["faction"] == "A" else 8589934770
    npcs_lua = lua.eval("DB.Npc.entities")
    # New dungeons QuestieDB doesn't file quests under yet: their quests, and the chain links
    # QuestieDB's data shows (as requirements, unless QuestieDB has one for the quest).
    found_quests, found_links = find_new_dungeon_quests(quests_lua, npcs_lua, curated)
    for b, a in found_links.items():
        quests_lua[b][Q_PRE_SINGLE] = lua.table(a)
    items_lua = lua.eval("DB.Item.entities")
    objects_lua = lua.eval("DB.Object.entities")

    def quest(qid):
        e = quests_lua[qid]
        return to_py(e) if e is not None else None

    def npc(nid):
        e = npcs_lua[nid]
        return to_py(e) if e is not None else None

    def item(iid):
        e = items_lua[iid]
        return to_py(e) if e is not None else None

    def obj(oid):
        e = objects_lua[oid]
        return to_py(e) if e is not None else None

    # Which instance does each quest belong to?
    area_to_key = {}
    for area_str, info in curated.items():
        area = int(area_str)
        areas = [area] + (dungeons.get(area, {}).get("alternates") or []) + EXTRA_QUEST_AREAS.get(info["key"], []) \
            + info.get("areas", []) \
            + (info.get("findQuests") or {}).get("areas", [])
        for a in areas:
            area_to_key.setdefault(a, []).append(info["key"])

    dungeon_quests = {info["key"]: [] for info in curated.values()}
    core = set()
    for qid, entity in quests_lua.items():
        zone = entity[Q_ZONE]
        if zone in area_to_key:
            for key in area_to_key[zone]:
                dungeon_quests[key].append(qid)
            core.add(qid)
    inside, log_only = find_inside_class_quests(quests_lua, npcs_lua, items_lua, objects_lua, area_to_key)
    # Quests added by hand (instances.json, "extraQuests"): ones the data can't tie to the
    # dungeon, like Shards of the Felvine (its shard lies in an object Alzzin leaves behind).
    extra = {info["key"]: info.get("extraQuests", []) for info in curated.values() if info.get("extraQuests")}
    for key, qids in list(found_quests.items()) + list(inside.items()) + list(extra.items()):
        for qid in qids:
            if qid not in dungeon_quests[key]:
                dungeon_quests[key].append(qid)
            core.add(qid)

    # Breadcrumbs ("Speak with Tabetha in Dustwallow Marsh", which only sends you to the giver of
    # Tiara of the Deep) aren't dungeon quests when the quest they lead to is already listed;
    # unless the breadcrumb itself sends you into the dungeon.
    for key, qids in dungeon_quests.items():
        names = [info["name"].lower() for info in curated.values() if info["key"] == key]
        if key in ("dme", "dmn", "dmw"):
            names.append("dire maul")
        listed = set(qids)
        keep = []
        for qid in qids:
            q = quest(qid)
            target = field(q, Q_BREADCRUMB_FOR)
            text = field(q, Q_OBJ_TEXT)
            text = " ".join(t for t in text if isinstance(t, str)) if isinstance(text, list) else (text or "")
            if target in listed and not any(n in text.lower() for n in names):
                continue
            keep.append(qid)
        dungeon_quests[key] = keep

    # Wings that share one instance and one quest area (Lower and Upper Blackrock Spire): a quest
    # goes under the wing whose bosses it's about, or whose name its text says. A quest that
    # names no boss of either stays under both.
    journal = json.loads((ROOT / "tools" / "boss_lists.json").read_text(encoding="utf-8"))["journal"]
    wing_npcs = {key: {n for _, npc_ids, _ in journal.get(slug, []) for n in npc_ids}
                 for key, slug in SPLIT_WINGS.items()}
    wing_words = {key: words for key, words in SPLIT_WORDS.items()}

    def quest_npcs(q):
        objectives = field(q, Q_OBJECTIVES) or []
        found = {field(o, 1) for o in (field(objectives, 1) or []) if field(o, 1)}
        for o in field(objectives, 3) or []:
            it = item(field(o, 1)) if field(o, 1) else None
            if it:
                found.update(ids(field(it, I_NPC_DROPS)))
        return found

    def wing_keep(key, qid):
        q = quest(qid)
        if q is None:
            return True
        text = field(q, Q_OBJ_TEXT)
        text = " ".join(t for t in text if isinstance(t, str)) if isinstance(text, list) else (text or "")
        text = (text + " " + (field(q, Q_NAME) or "")).lower()
        others = [k for k in SPLIT_WINGS if k != key]
        if field(q, Q_NAME) in SPLIT_QUESTS["none"]:
            return False
        if field(q, Q_NAME) in SPLIT_QUESTS.get(key, []):
            return True
        if any(field(q, Q_NAME) in SPLIT_QUESTS.get(k, []) for k in others):
            return False
        if any(w in text for w in wing_words[key]):
            return True
        if any(w in text for k in others for w in wing_words[k]):
            return False
        npcs = quest_npcs(q)
        if npcs & wing_npcs[key]:
            return True
        return not any(npcs & wing_npcs[k] for k in others)

    for key in SPLIT_WINGS:
        if key in dungeon_quests:
            dungeon_quests[key] = [qid for qid in dungeon_quests[key] if wing_keep(key, qid)]
        if key in log_only:
            log_only[key] = [qid for qid in log_only[key] if wing_keep(key, qid)]

    # Lead-in quests (everything that must be done first) and direct follow-ups.
    wanted = set(core)
    todo = list(core)
    while todo:
        qid = todo.pop()
        q = quest(qid)
        for pre in ids(field(q, Q_PRE_SINGLE)) + ids(field(q, Q_PRE_GROUP)):
            if pre not in wanted and quests_lua[pre] is not None:
                wanted.add(pre)
                todo.append(pre)
    # The Tier 0.5 quests (shown only while in your log): their own data, no lead-ins.
    for qids in log_only.values():
        wanted.update(qids)
    followups = {}
    for qid, entity in quests_lua.items():
        q = None
        pres = ids(to_py(entity[Q_PRE_SINGLE])) + ids(to_py(entity[Q_PRE_GROUP]))
        hit = [p for p in pres if p in core]
        if hit and qid not in wanted:
            wanted.add(qid)
            followups[qid] = hit

    # Reward items: QuestieDB records, per item, which quests reward it.
    rewards = {}
    for iid, entity in items_lua.items():
        for qid in ids(to_py(entity[I_QUEST_REWARDS])):
            if qid in wanted:
                rewards.setdefault(qid, []).append(iid)

    horde = 8589934770
    alliance = 4294967373

    def faction_of(mask):
        if not mask:
            return None
        h = bool(mask & horde & ~alliance) or mask == horde
        a = bool(mask & alliance & ~horde) or mask == alliance
        if h and not a:
            return "H"
        if a and not h:
            return "A"
        return None

    def place(spawns):
        """First spawn -> (uiMapID, x, y)."""
        if not isinstance(spawns, dict):
            return None
        for area, points in sorted(spawns.items()):
            ui = area_to_ui.get(area)
            if ui and points:
                x, y = points[0][0], points[0][1]
                if x >= 0 and y >= 0:
                    return ui, round(x / 100, 4), round(y / 100, 4)
        return None

    npc_refs, obj_refs, item_refs = set(), set(), set()
    quest_rows = {}
    for qid in sorted(wanted):
        q = quest(qid)
        if not q:
            continue
        started = field(q, Q_STARTED_BY) or []
        finished = field(q, Q_FINISHED_BY) or []
        start_npcs, start_objs, start_items = (ids(field(started, i)) for i in (1, 2, 3))
        end_npcs, end_objs = (ids(field(finished, i)) for i in (1, 2))
        objectives = field(q, Q_OBJECTIVES) or []
        obj_items = [field(o, 1) for o in (field(objectives, 3) or []) if field(o, 1)]
        obj_creatures = [field(o, 1) for o in (field(objectives, 1) or []) if field(o, 1)]
        obj_objects = [field(o, 1) for o in (field(objectives, 2) or []) if field(o, 1)]
        npc_refs.update(start_npcs + end_npcs + obj_creatures)
        obj_refs.update(start_objs + end_objs)
        item_refs.update(start_items + obj_items)
        text = field(q, Q_OBJ_TEXT)
        if isinstance(text, list):
            text = " ".join(t for t in text if isinstance(t, str))
        quest_rows[qid] = {
            "name": field(q, Q_NAME),
            "level": field(q, Q_LEVEL),
            "req": field(q, Q_REQ_LEVEL),
            "faction": faction_of(field(q, Q_RACES)),
            "classes": field(q, Q_CLASSES) or None,
            "text": text,
            "startNpc": start_npcs, "startObject": start_objs, "startItem": start_items,
            "endNpc": end_npcs, "endObject": end_objs,
            "preAny": ids(field(q, Q_PRE_SINGLE)), "preAll": ids(field(q, Q_PRE_GROUP)),
            "items": obj_items, "kills": obj_creatures, "objects": obj_objects,
            "rewards": sorted(rewards.get(qid, [])),
            "repeatable": bool((field(q, Q_SPECIAL_FLAGS) or 0) & 1),
            "followUp": followups.get(qid),
            # Items the quest may have you use: the one the quest giver hands you, other items it
            # needs, and its objective items. The tracker shows one when it's in your bags and
            # can be used (the game says which; most objective items can't).
            "rep": field(q, Q_REQ_MIN_REP) or None,
            # Quests you can do only one of (two versions of one quest): the game offers one.
            "exclusive": ids(field(q, Q_EXCLUSIVE_TO)),
            "use": list(dict.fromkeys(one_or_ids(field(q, Q_SOURCE_ITEM)) + one_or_ids(field(q, Q_REQ_SOURCE_ITEMS)) + obj_items)),
        }

    # Who drops the objective items and the items that start quests?
    for iid in list(item_refs):
        it = item(iid)
        npc_refs.update(ids(field(it, I_NPC_DROPS))[:6])

    npc_rows = {}
    for nid in sorted(npc_refs):
        n = npc(nid)
        if not n:
            continue
        npc_rows[nid] = {
            "name": field(n, N_NAME), "sub": field(n, N_SUBNAME),
            "minLevel": field(n, N_MIN_LEVEL), "maxLevel": field(n, N_MAX_LEVEL),
            "rank": field(n, N_RANK), "where": place(field(n, N_SPAWNS)), "zone": field(n, N_ZONE),
        }
    obj_rows = {}
    for oid in sorted(obj_refs):
        o = obj(oid)
        if o:
            obj_rows[oid] = {"name": field(o, O_NAME), "where": place(field(o, O_SPAWNS))}
    item_rows = {}
    for iid in sorted(item_refs):
        it = item(iid)
        if it:
            item_rows[iid] = {"name": field(it, I_NAME), "drops": ids(field(it, I_NPC_DROPS))[:6],
                              "objects": ids(field(it, I_OBJECT_DROPS))[:6], "starts": field(it, I_START_QUEST)}

    try:
        rev = subprocess.check_output(["git", "-C", str(qdb), "rev-parse", "--short", "HEAD"], text=True).strip()
    except Exception:
        rev = "unknown"

    def lua_list(values):
        return "{" + ",".join(str(v) for v in values) + "}"

    def lua_where(w):
        return "{%d,%.4f,%.4f}" % w if w else "nil"

    out = [
        "-- AUTO GENERATED by tools/build_quests.py. Do not edit by hand.",
        f"-- Source: QuestieDB (GPL-3.0) Forever data with all corrections applied, revision {rev}.",
        "local _, ns = ...",
        "",
        "-- [instanceKey] = { questID, ... }",
        "ns.DungeonQuests = {",
    ]
    for key in sorted(dungeon_quests):
        out.append(f"    [{lua_str(key)}] = {lua_list(sorted(dungeon_quests[key]))},")
    out += ["}", "",
            "-- [instanceKey] = { questID, ... } shown only while in your quest log (the Tier 0.5 set quests)",
            "ns.DungeonLogOnlyQuests = {"]
    for key in sorted(log_only):
        out.append(f"    [{lua_str(key)}] = {lua_list(sorted(set(log_only[key])))},")
    out += ["}", "",
            "-- [questID] = { name, level, requiredLevel, faction ('H'/'A'/nil), objective text,",
            "--   startNpc, startObject, startItem, endNpc, endObject, preAny, preAll, objectiveItems, rewards,",
            "--   classes, repeatable, followUpOf, objectiveCreatures, useItems, minReputation {factionID, value}, exclusiveTo }",
            "ns.Quests = {"]
    for qid, r in quest_rows.items():
        parts = [
            lua_str(r["name"] or "?"), str(r["level"] or 0), str(r["req"] or 0),
            lua_str(r["faction"]) if r["faction"] else "nil",
            lua_str(r["text"]) if r["text"] else "nil",
            lua_list(r["startNpc"]), lua_list(r["startObject"]), lua_list(r["startItem"]),
            lua_list(r["endNpc"]), lua_list(r["endObject"]),
            lua_list(r["preAny"]), lua_list(r["preAll"]), lua_list(r["items"]), lua_list(r["rewards"]),
            str(r["classes"]) if r["classes"] else "nil",
            "true" if r["repeatable"] else "nil",
            lua_list(r["followUp"]) if r["followUp"] else "nil",
            lua_list(r["kills"]),
            lua_list(r["use"]) if r["use"] else "nil",
            lua_list(r["rep"]) if r["rep"] else "nil",
            lua_list(r["exclusive"]) if r["exclusive"] else "nil",
        ]
        out.append(f"    [{qid}] = {{{','.join(parts)}}},")
    out += ["}", "", "-- [npcID] = { name, title, minLevel, maxLevel, rank, {uiMapID, x, y} }", "ns.NPCs = {"]
    for nid, r in npc_rows.items():
        out.append("    [%d] = {%s,%s,%d,%d,%d,%s}," % (
            nid, lua_str(r["name"] or "?"), lua_str(r["sub"]) if r["sub"] else "nil",
            r["minLevel"] or 0, r["maxLevel"] or 0, r["rank"] or 0, lua_where(r["where"])))
    out += ["}", "", "-- [objectID] = { name, {uiMapID, x, y} }", "ns.Objects = {"]
    for oid, r in obj_rows.items():
        out.append("    [%d] = {%s,%s}," % (oid, lua_str(r["name"] or "?"), lua_where(r["where"])))
    out += ["}", "", "-- [itemID] = { name, droppedByNpcs, droppedByObjects, startsQuest }", "ns.QuestItems = {"]
    for iid, r in item_rows.items():
        out.append("    [%d] = {%s,%s,%s,%s}," % (iid, lua_str(r["name"] or "?"), lua_list(r["drops"]),
                                                  lua_list(r["objects"]), r["starts"] or "nil"))
    out.append("}")
    out += [""] + target_lines(quest_rows, item)
    OUT.write_text("\n".join(out) + "\n", encoding="utf-8")

    total = sum(len(v) for v in dungeon_quests.values())
    print(f"Wrote {OUT.relative_to(ROOT)}: {total} dungeon quests, {len(quest_rows)} quests incl. lead-ins/follow-ups, "
          f"{len(npc_rows)} NPCs, {len(obj_rows)} objects, {len(item_rows)} quest items, "
          f"{sum(len(v) for v in rewards.values())} reward items, {OUT.stat().st_size // 1024} KB")
    for key in sorted(dungeon_quests, key=lambda k: -len(dungeon_quests[k])):
        print(f"  {key}: {len(dungeon_quests[key])}")


if __name__ == "__main__":
    main()
