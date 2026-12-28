local _, ns = ...

----------------------------------------------------------------------
-- Notes which 3D model a boss uses when you pull it, for the bosses new in WoW Forever that have
-- no picture yet. The game keeps a boss's name and creature number secret inside dungeons, but it
-- does say which encounter starts, and a model frame drawing "boss1" tells the model file. With
-- the game's own tables, that model file leads to the picture (tools/resolve_model_files.py).
-- Saved as modelFiles[encounterID] = { fileID, ... } in the addon's settings; /bdm models shows them.
----------------------------------------------------------------------

local model

-- What happened at the last pulls, for /bdm models (kept in the settings, the last 10).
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

local function Note(encounterID, encounterName)
    if not encounterID then return end
    if HasPicture(encounterID) then
        Log(("encounter %d (%s): has a picture already"):format(encounterID, tostring(encounterName)))
        return
    end
    model = model or CreateFrame("PlayerModel", nil, UIParent)
    model:SetSize(1, 1)
    model:SetPoint("BOTTOMLEFT", UIParent, "BOTTOMLEFT", -10, -10) -- off screen
    local files = {}
    local units = { "boss1", "boss2", "boss3", "boss4", "boss5" }
    local i = 0
    local seen = {}
    local function Next()
        i = i + 1
        local unit = units[i]
        if not unit then
            if #files > 0 then
                ns.db.modelFiles = ns.db.modelFiles or {}
                ns.db.modelFiles[encounterID] = files
            end
            Log(("encounter %d (%s): %s"):format(encounterID, tostring(encounterName),
                #files > 0 and ("model " .. table.concat(files, ", ")) or ("no model (" .. table.concat(seen, "; ") .. ")")))
            model:ClearModel()
            return
        end
        local okExists, exists = pcall(UnitExists, unit)
        if not (okExists and exists == true) then
            table.insert(seen, unit .. " " .. (okExists and "not there" or "hidden"))
            return Next()
        end
        model:ClearModel()
        model:SetUnit(unit)
        C_Timer.After(0.5, function()
            local ok, id = pcall(model.GetModelFileID, model)
            table.insert(seen, unit .. " " .. (ok and tostring(id) or "error"))
            if ok and type(id) == "number" and id > 0 then
                local seen = false
                for _, f in ipairs(files) do if f == id then seen = true end end
                if not seen then table.insert(files, id) end
            end
            Next()
        end)
    end
    Next()
end

function ns:PrintModelNotes()
    local n = 0
    for encounterID, files in pairs(ns.db.modelFiles or {}) do
        n = n + 1
        DEFAULT_CHAT_FRAME:AddMessage(("  encounter %d: model %s"):format(encounterID, table.concat(files, ", ")))
    end
    ns:Print(("%d boss model(s) noted for pictures."):format(n))
    if ns.db.modelLog and #ns.db.modelLog > 0 then
        DEFAULT_CHAT_FRAME:AddMessage("Last pulls:")
        for _, line in ipairs(ns.db.modelLog) do DEFAULT_CHAT_FRAME:AddMessage("  " .. line) end
    else
        DEFAULT_CHAT_FRAME:AddMessage("No boss fight seen since this was added.")
    end
end

function ns:InitModelNotes()
    local f = CreateFrame("Frame")
    f:RegisterEvent("ENCOUNTER_START")
    f:SetScript("OnEvent", function(_, _, encounterID, encounterName)
        -- A moment after the pull, when the boss frames are there.
        C_Timer.After(1.5, function()
            local ok, err = pcall(Note, encounterID, encounterName)
            if not ok then pcall(Log, "error: " .. tostring(err)) end
        end)
    end)
end
