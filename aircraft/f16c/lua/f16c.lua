-- F-16C Block 50. All indicators are read-only, using the stock cockpit.
local M = {id = "f16c"}
local lastPoll, paramSlots, paramCheck, helmet
local args = {
    sym = 190, brt = 191, depr = 192, cont = 193, gain = 189, drift = 186,
    roll = 108, pitch = 109, master = 105, laser = 103, selector = 158,
    left = 613, right = 614, ten = 730, one = 731, hundreds = 732,
}

---@param name string DCS aircraft identifier
---@return boolean
function M.matches(name)
    return name == "F-16C_50" or name == "F-16C"
end

---Drop the previous mission's timing and cockpit parameter handles.
function M.reset()
    lastPoll, paramSlots, paramCheck, helmet = nil, nil, nil, nil
end

---@param common table Shared export helpers
---@param index integer DCS indicator number
---@return table[]
local function indication(common, index)
    if type(list_indication) ~= "function" then return {} end
    local ok, raw = pcall(list_indication, index)
    if not ok then return {} end
    local items = {}
    local seen = {}
    local bytes = 0
    for _, item in ipairs(common.parseIndicationBlocks(raw)) do
        local text = index == 6 and item.val or common.trimString(item.val)
        local base = item.name:gsub("_Outlined", "")
        local key = base .. "\0" .. text
        if text:find("%S") and not seen[key] then
            seen[key] = true
            local name = base:gsub("Unic ID: %d+", ""):sub(1, 96)
            bytes = bytes + #name + #text + 25
            if bytes > 9000 then break end
            items[#items+1] = {name=name, val=text}
        end
    end
    return items
end

-- Never assume list_indication order is the order of the TWS emitters.
---@param x unknown
---@return boolean
local function finite(x)
    return type(x) == "number" and x == x and math.abs(x) < math.huge
end

-- Conventional ALR codes are only hints. The browser verifies the proposed
-- multiset against the actual cockpit labels before attaching them to bearings.
local codes = {
    ["F-16C_50"]="16", ["F-16C bl.52d"]="16", ["F-16A"]="16",
    ["FA-18C_hornet"]="18", ["F/A-18C"]="18", ["F-14B"]="14", ["F-14A-135-GR"]="14",
    ["F-15C"]="15", ["F-15ESE"]="15", ["JF-17"]="JF",
    ["MiG-29A"]="29", ["MiG-29S"]="29", ["MiG-29G"]="29", ["MiG-29 Fulcrum"]="29",
    ["Su-27"]="29", ["Su-33"]="29", ["MiG-21Bis"]="21", ["MiG-31"]="31",
    ["Kub 1S91 str"]="6", ["Osa 9A33 ln"]="8", ["S-300PS 40B6M tr"]="10",
    ["S-300PS 5H63C 30H6_tr"]="10", ["SA-11 Buk LN 9A310M1"]="11",
    ["Tor 9A331"]="15", ["2S6 Tunguska"]="19", ["Gepard"]="A",
    ["ZSU-23-4 Shilka"]="A", ["Patriot str"]="P",
}

---@param unit string|table|nil
---@return string|nil
local function codeFor(unit)
    if type(unit) == "string" then return codes[unit] end
    if type(unit) ~= "table" or type(LoGetNameByType) ~= "function" then return end
    if not (finite(unit.level1) and finite(unit.level2) and finite(unit.level3) and finite(unit.level4)) then return end
    local ok, name = pcall(LoGetNameByType, unit.level1, unit.level2, unit.level3, unit.level4)
    if ok then return codes[name] end
end

---@param out table[]
---@param az number Bearing in radians
---@param power number|nil
---@param signal string|number|nil
---@param unit string|table|nil
local function addContact(out, az, power, signal, unit)
    if not finite(az) or math.abs(az) > 2 * math.pi + 0.001 then return end
    out[#out+1] = {az=az, code=codeFor(unit), power=finite(power) and power or nil,
        signal=type(signal) == "string" and signal or nil}
end

---Bind only names published by the running cockpit. Creating speculative
---handles would leave fake parameters behind for other export clients.
---@param dump string
---@return table|nil
local function bindHelmet(dump)
    local function listed(name)
        if not dump:find("%f[%w_]" .. name .. "%f[^%w_]") then return end
        local ok, handle = pcall(get_param_handle, name)
        if ok then return handle end
    end
    local h = {count=listed("HMD_IN_RWR_SHOW_NUM"), symbol=listed("HMD_F16_IN_RWR_PRIOR_SYMBOL")}
    if not h.count then return end
    for n=1,6 do
        local slot = {}
        for _, key in ipairs({"VALID", "AZIMUTH", "SYMBOL_1", "SYMBOL_2"}) do
            slot[key] = listed("HMD_IN_RWR_THREAT_" .. key .. "_" .. n)
        end
        h[n] = slot
    end
    return h
end

---On 2.9.34 a single priority vector can be live while VALID_1 and both
---generic symbol fields are zero. Only this case uses the packed priority
---symbol (49054 means '16'). Every other slot must identify itself.
---@param labels string[] Current ALR symbols, including duplicate types
---@return table[]|nil
---@return string|nil
local function helmetContacts(labels)
    if not helmet or #labels == 0 then return end
    local count = helmet.count:get()
    if not finite(count) or count < 1 or count > 6 or count%1 ~= 0 then return end
    local out, remaining = {}, {}
    for _, label in ipairs(labels) do remaining[label] = (remaining[label] or 0) + 1 end
    for n=1,count do
        local slot = helmet[n]
        local ok, az, a, b, primary = pcall(function()
            local angle = slot.AZIMUTH and slot.AZIMUTH:get()
            if not finite(angle) or math.abs(angle) > 2*math.pi + 0.001 then return end
            if count == 1 and helmet.symbol then
                local packed = helmet.symbol:get()
                if finite(packed) and packed > 0 and packed%1 == 0 then
                    return angle, math.floor(packed/1000), packed%1000, true
                end
            end
            if slot.VALID and slot.VALID:get() == 1 and slot.SYMBOL_1 and slot.SYMBOL_2 then
                return angle, slot.SYMBOL_1:get(), slot.SYMBOL_2:get()
            end
        end)
        if ok and finite(a) and finite(b) and a%1 == 0 and b%1 == 0
                and a >= 0 and b >= 0 and a <= 126 and b <= 126 then
            local code = string.char(a,b):gsub("[%z ]","")
            if code:match("^[A-Z0-9]+$") and (remaining[code] or 0) > 0 then
                remaining[code] = remaining[code] - 1
                -- Helmet angles increase to port. Canvas angles increase clockwise.
                out[#out+1] = {az=-az, code=code, primary=primary}
            end
        end
    end
    if #out > 0 then return out, "hmd" end
end

---Read only the visible CMDS fields. A blank or unpowered display has
---unknown inventory. Numeric zero is a valid, distinct indication.
---@param c table
---@param state table
local function readCmds(c, state)
    for _, item in ipairs(indication(c, 16)) do
        local field = item.name == "CMDS_CH_Amount" and "chaff"
            or item.name == "CMDS_FL_Amount" and "flare"
        if field and item.val:match("^%d%d?%d?$") then state[field] = tonumber(item.val) end
    end
end

-- Some cockpit implementations expose their RWR through named parameters.
-- get_param_handle may create a missing parameter. Bind only listed names,
-- and only when we can check that the contact is actually active.
---@param now number
---@param labels string[]
---@return table[]|nil, string|nil
local function cockpitContacts(now, labels)
    if type(list_cockpit_params) ~= "function" or type(get_param_handle) ~= "function" then return end
    if not paramSlots and (not paramCheck or now < paramCheck or now-paramCheck >= 15) then
        paramCheck = now
        local ok, dump = pcall(list_cockpit_params)
        if not ok or type(dump) ~= "string" then return end
        helmet = bindHelmet(dump)
        local slots, seen = {}, {}
        for prefix in dump:gmatch("(RWR_CONTACT_%d+_)AZIMUTH%f[%W]") do
            if not seen[prefix] and dump:find(prefix.."POWER", 1, true)
                    and dump:find(prefix.."SIGNAL", 1, true) then
                seen[prefix] = true
                local slot = {}
                for _, key in ipairs({"AZIMUTH", "POWER", "SIGNAL"}) do
                    local valid, handle = pcall(get_param_handle, prefix..key)
                    if valid and handle then slot[key] = handle end
                end
                if dump:find(prefix.."UNIT_TYPE", 1, true) then
                    local valid, handle = pcall(get_param_handle, prefix.."UNIT_TYPE")
                    if valid then slot.UNIT_TYPE = handle end
                end
                if slot.AZIMUTH and slot.POWER and slot.SIGNAL then slots[#slots+1] = slot end
                if #slots >= 16 then break end
            end
        end
        if #slots > 0 then paramSlots = slots end
    end
    local out = {}
    for _, s in ipairs(paramSlots or {}) do
        local ok, az, power, signal, unit = pcall(function()
            return s.AZIMUTH:get(), s.POWER:get(), s.SIGNAL:get(), s.UNIT_TYPE and s.UNIT_TYPE:get()
        end)
        if ok and finite(power) and power > 0 and finite(signal) and signal > 0 then
            addContact(out, az, power, nil, unit)
        end
    end
    if #out > 0 then return out, "params" end
    return helmetContacts(labels)
end

---@param now number
---@param labels string[]
---@return table[]|nil, string
local function threats(now, labels)
    if type(LoIsSensorExportAllowed) == "function" then
        local ok, allowed = pcall(LoIsSensorExportAllowed)
        if not ok or not allowed then return nil, "restricted" end
    end
    local available = false
    if type(LoGetTWSInfo) == "function" then
        local ok, tws = pcall(LoGetTWSInfo)
        if ok and type(tws)=="table" and type(tws.Emitters)=="table" then
            available = true
            local out = {}
            for _, e in pairs(tws.Emitters) do
                if type(e) == "table" then addContact(out, e.Azimuth, e.Power, e.SignalType, e.Type) end
                if #out >= 16 then break end
            end
            if #out > 0 then return out, "tws" end
        end
    end
    local ok, extra, source = pcall(cockpitContacts, now, labels)
    if ok and extra and #extra > 0 then return extra, source end
    return nil, (available or paramSlots) and "empty" or "unavailable"
end

---@param c table Shared export helpers
---@param state table Receives the displayed labels and mode
local function readRwr(c, state)
    for _, index in ipairs({17, 13}) do
        local slots = {}
        for _, item in ipairs(indication(c, index)) do
            local name = item.name:gsub("^Enlarged", "")
            local n = tonumber(name:match("^ThreatSymbol(%d+)$"))
            if n and n >= 1 and n <= 16 then
                slots[n] = item.val
            elseif name == "SearchMode" or name == "AltLowMode" then
                state.rwrMode = item.val
            end
        end
        for n=1,16 do
            if slots[n] then table.insert(state.rwr, slots[n]) end
        end
        if #state.rwr > 0 then break end
    end
end

---@param ctx table Export bridge context
---@param now number Model time in seconds
---@param own table Current player aircraft
local function collect(ctx, now, own)
    if lastPoll and now >= lastPoll and now - lastPoll < 0.15 then return end
    lastPoll = now
    local c = ctx.common
    local state = {
        type="f16c", module=M.id, aircraft=own.Name, ded=indication(c, 6),
        args={}, rwr={},
    }
    for name, id in pairs(args) do state.args[name] = c.readArg(id) end
    readRwr(c, state)
    state.contacts, state.rwrSource = threats(now, state.rwr)
    pcall(readCmds, c, state)
    local wire = c.encodeJsonValue(state)
    if #wire < 60000 then ctx.sendIfChanged("f16c", wire, now, wire) end
end

---Read indicators only while the aircraft is available.
---@param ctx table Export bridge context
---@param now number Model time in seconds
---@param own table|nil Current player aircraft if available
function M.poll(ctx, now, own)
    if own and M.matches(own.Name) then pcall(collect, ctx, now, own) end
end

return M
