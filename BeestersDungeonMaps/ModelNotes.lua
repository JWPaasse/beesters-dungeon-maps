local _, ns = ...

----------------------------------------------------------------------
-- Notes which 3D model a boss uses when you fight it, for the bosses new in WoW Forever that have
-- no picture yet. The game keeps a boss's name and creature number secret inside dungeons, but it
-- does say which encounter starts, and a model frame drawing a unit tells the model file. With
-- the game's own tables, that model file leads to the picture (tools/resolve_model_files.py).
--
-- Where from: the boss frames (boss1..boss5) when the fight has them; many of the new raids'
-- fights don't, so also whatever you target during the fight. Targets that look like a boss
-- (level ??, or an elite) count first, then the one targeted most.
-- Saved as modelFiles[encounterID] = { fileID, ... } in the addon's settings; /bdm models shows them.
----------------------------------------------------------------------

local model
local fight -- { id, name, counts = {fileID = n}, bossLike = {fileID = true}, sources = {...} }

-- What happened at the last fights, for /bdm models (kept in the settings, the last 10).
local function Log(text)
    ns.db.modelLog = ns.db.modelLog or {}
    table.insert(ns.db.modelLog, date("%H:%M") .. " " .. text)
    while #ns.db.modelLog > 10 do table.remove(ns.db.modelLog, 1) end
end

local function HasPicture(encounterID)
    for _, list in pairs(ns.Bosses or {}) do
        for _, b in ipairs(list) do
            if b[1] == encounterID then
                return (b[3] and ns.BossModels and ns.BossModels[b[3]] ~= nil)
                    or (ns.EncounterModels and ns.EncounterModels[encounterID] ~= nil)
            end
        end
    end
    return true -- not one of ours
end

local function Exists(unit)
    local ok, exists = pcall(UnitExists, unit)
    return ok and exists == true
end

-- Level ?? or an elite: likely the boss rather than an add. False when the game won't say.
local function LooksLikeBoss(unit)
    local okL, level = pcall(UnitLevel, unit)
    if okL and level == -1 then return true end
    local okC, class = pcall(UnitClassification, unit)
    return okC and (class == "worldboss" or class == "elite" or class == "rareelite") or false
end

local function Friendly(unit)
    local ok, friend = pcall(UnitIsFriend, "player", unit)
    local okP, isPlayer = pcall(UnitIsPlayer, unit)
    return (ok and friend == true) or (okP and isPlayer == true)
end

-- Reading a unit's model takes a moment; one at a time.
local queue, busy = {}, false

local function ReadNext()
    if busy or #queue == 0 then return end
    local job = table.remove(queue, 1)
    if not fight or fight.id ~= job.id or not Exists(job.unit) then return ReadNext() end
    busy = true
    model = model or CreateFrame("PlayerModel", nil, UIParent)
    model:SetSize(1, 1)
    model:SetPoint("BOTTOMLEFT", UIParent, "BOTTOMLEFT", -10, -10) -- off screen
    model:ClearModel()
    model:SetUnit(job.unit)
    C_Timer.After(0.5, function()
        local ok, id = pcall(model.GetModelFileID, model)
        model:ClearModel()
        busy = false
        if fight and fight.id == job.id and ok and type(id) == "number" and id > 0 then
            fight.counts[id] = (fight.counts[id] or 0) + 1
            if job.boss then fight.bossLike[id] = true end
            fight.sources[id] = fight.sources[id] or job.unit
        end
        ReadNext()
    end)
end

local function Read(unit, boss)
    if not fight or not Exists(unit) or Friendly(unit) then return end
    table.insert(queue, { id = fight.id, unit = unit, boss = boss })
    ReadNext()
end

local function ReadBossFrames()
    for i = 1, 5 do Read("boss" .. i, true) end
end

local function Start(encounterID, encounterName)
    fight = nil
    if not encounterID then return end
    if HasPicture(encounterID) then
        Log(("encounter %d (%s): has a picture already"):format(encounterID, tostring(encounterName)))
        return
    end
    fight = { id = encounterID, name = encounterName, counts = {}, bossLike = {}, sources = {} }
    Read("target", LooksLikeBoss("target"))
    -- The boss frames come a moment after the pull, sometimes later in the fight.
    C_Timer.After(1.5, ReadBossFrames)
    C_Timer.After(5, ReadBossFrames)
end

local function Finish()
    local f = fight
    fight = nil
    if not f then return end
    local files = {}
    for id in pairs(f.counts) do table.insert(files, id) end
    table.sort(files, function(a, b)
        local ba, bb = f.bossLike[a] and 1 or 0, f.bossLike[b] and 1 or 0
        if ba ~= bb then return ba > bb end
        if f.counts[a] ~= f.counts[b] then return f.counts[a] > f.counts[b] end
        return a < b
    end)
    if #files > 0 then
        ns.db.modelFiles = ns.db.modelFiles or {}
        ns.db.modelFiles[f.id] = files
        local parts = {}
        for _, id in ipairs(files) do
            table.insert(parts, ("%d (%s%s)"):format(id, f.sources[id], f.bossLike[id] and ", boss" or ""))
        end
        Log(("encounter %d (%s): model %s"):format(f.id, tostring(f.name), table.concat(parts, ", ")))
    else
        Log(("encounter %d (%s): no model; no boss frames, and nothing targeted"):format(f.id, tostring(f.name)))
    end
end

function ns:PrintModelNotes()
    local n = 0
    for encounterID, files in pairs(ns.db.modelFiles or {}) do
        n = n + 1
        DEFAULT_CHAT_FRAME:AddMessage(("  encounter %d: model %s"):format(encounterID, table.concat(files, ", ")))
    end
    ns:Print(("%d boss model(s) noted for pictures."):format(n))
    if ns.db.modelLog and #ns.db.modelLog > 0 then
        DEFAULT_CHAT_FRAME:AddMessage("Last fights:")
        for _, line in ipairs(ns.db.modelLog) do DEFAULT_CHAT_FRAME:AddMessage("  " .. line) end
    else
        DEFAULT_CHAT_FRAME:AddMessage("No boss fight seen since this was added.")
    end
end

function ns:InitModelNotes()
    local f = CreateFrame("Frame")
    f:RegisterEvent("ENCOUNTER_START")
    f:RegisterEvent("ENCOUNTER_END")
    f:RegisterEvent("PLAYER_TARGET_CHANGED")
    f:RegisterEvent("INSTANCE_ENCOUNTER_ENGAGE_UNIT")
    f:SetScript("OnEvent", function(_, event, encounterID, encounterName)
        local ok, err = pcall(function()
            if event == "ENCOUNTER_START" then
                Start(encounterID, encounterName)
            elseif event == "ENCOUNTER_END" then
                Finish()
            elseif event == "PLAYER_TARGET_CHANGED" then
                if fight then Read("target", LooksLikeBoss("target")) end
            elseif event == "INSTANCE_ENCOUNTER_ENGAGE_UNIT" then
                if fight then ReadBossFrames() end
            end
        end)
        if not ok then pcall(Log, "error: " .. tostring(err)) end
    end)
end
