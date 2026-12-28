local _, ns = ...

----------------------------------------------------------------------
-- Notes which 3D model a boss uses when you pull it, for the bosses new in WoW Forever that have
-- no picture yet. The game keeps a boss's name and creature number secret inside dungeons, but it
-- does say which encounter starts, and a model frame drawing "boss1" tells the model file. With
-- the game's own tables, that model file leads to the picture (tools/resolve_model_files.py).
-- Saved as modelFiles[encounterID] = { fileID, ... } in the addon's settings; /bdm models shows them.
----------------------------------------------------------------------

local model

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

local function Note(encounterID)
    if not encounterID or HasPicture(encounterID) then return end
    model = model or CreateFrame("PlayerModel", nil, UIParent)
    model:SetSize(1, 1)
    model:SetPoint("BOTTOMLEFT", UIParent, "BOTTOMLEFT", -10, -10) -- off screen
    local files = {}
    local units = { "boss1", "boss2", "boss3", "boss4", "boss5" }
    local i = 0
    local function Next()
        i = i + 1
        local unit = units[i]
        if not unit then
            if #files > 0 then
                ns.db.modelFiles = ns.db.modelFiles or {}
                ns.db.modelFiles[encounterID] = files
            end
            model:ClearModel()
            return
        end
        if not UnitExists(unit) then return Next() end
        model:ClearModel()
        model:SetUnit(unit)
        C_Timer.After(0.5, function()
            local ok, id = pcall(model.GetModelFileID, model)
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
end

function ns:InitModelNotes()
    local f = CreateFrame("Frame")
    f:RegisterEvent("ENCOUNTER_START")
    f:SetScript("OnEvent", function(_, _, encounterID)
        -- A moment after the pull, when the boss frames are there.
        C_Timer.After(1.5, function() pcall(Note, encounterID) end)
    end)
end
