---DCS GlassPad module script for the F-4E Phantom II WSO navigation computer.
---
---The AN/ASN-46A navigation computer panel (WSO right console, aft section)
---is read entirely from cockpit draw arguments 900..948 on device 0. Those
---arguments expose the mechanical drum counters, selector detents, the
---SET/NORMAL/FIX switch, the magnetic-variation sync meter and the four
---indicator lamps, so the browser panel mirrors the real cockpit.

---@type DcsGlassPadCommon|nil
local common = nil

local MODULE_ID = "f4e"
local SEAT = "wso"
local MAIN_DEVICE_ID = 0

---Cockpit draw arguments (Cockpit/draw_args.lua, NAV_COMP_RIO_* block).
---Keep in sync with ARG_IDS in aircraft/f4e/module.py.
local NAV_ARGS = {
    function_selector = 900,
    wind_mag_knob = 901,
    wind_mag_ones = 902,
    wind_mag_tens = 903,
    wind_mag_hundreds = 904,
    wind_dir_knob = 905,
    wind_dir_ones = 906,
    wind_dir_tens = 907,
    wind_dir_hundreds = 908,
    mag_var_knob = 909,
    mag_var_flag = 910,
    mag_var_ones = 911,
    mag_var_tens = 912,
    mag_var_hundreds = 913,
    pos_lat_knob = 914,
    pos_lat_ones = 915,
    pos_lat_tens = 916,
    pos_lat_hundreds = 917,
    pos_lat_thousands = 918,
    pos_lat_flag = 919,
    pos_long_knob = 920,
    pos_long_flag = 921,
    pos_long_ones = 922,
    pos_long_tens = 923,
    pos_long_hundreds = 924,
    pos_long_thousands = 925,
    pos_long_tenthousands = 926,
    target_lat_knob = 927,
    target_lat_ones = 928,
    target_lat_tens = 929,
    target_lat_hundreds = 930,
    target_lat_thousands = 931,
    target_lat_flag = 932,
    target_long_knob = 933,
    target_long_flag = 934,
    target_long_ones = 935,
    target_long_tens = 936,
    target_long_hundreds = 937,
    target_long_thousands = 938,
    target_long_tenthousands = 939,
    position_update = 940,
    sync_meter = 941,
    test_cap_off = 942,
    lat_sync = 943,
    long_sync = 944,
    air_data_mode = 945,
    mag_var_push = 946,
    pos_lat_push = 947,
    pos_long_push = 948,
}

---Weapons delivery group draw arguments (WRCS windows and knobs, weapon
---delivery switches, cursor control panel).  All live on device 0; keep in
---sync with ARG_IDS in aircraft/f4e/module.py.
local WEAPON_ARGS = {
    wrcs_ns_100 = 308,
    wrcs_ns_10 = 309,
    wrcs_ns_1 = 310,
    wrcs_ew_100 = 311,
    wrcs_ew_10 = 312,
    wrcs_ew_1 = 313,
    wrcs_adv_100 = 314,
    wrcs_adv_10 = 315,
    wrcs_adv_1 = 316,
    wrcs_rng_100 = 317,
    wrcs_rng_10 = 318,
    wrcs_rng_1 = 319,
    wrcs_alt_100 = 324,
    wrcs_alt_10 = 325,
    wrcs_alt_1 = 326,
    wrcs_drag_100 = 327,
    wrcs_drag_10 = 328,
    wrcs_drag_1 = 329,
    wrcs_ns_knob = 320,
    wrcs_ew_knob = 321,
    wrcs_adv_knob = 322,
    wrcs_rng_knob = 323,
    wrcs_alt_knob = 330,
    wrcs_drag_knob = 331,
    wrcs_delivery_mode = 332,
    wrcs_ns_sign = 345,
    wrcs_ew_sign = 346,
    deliv_activate = 1016,
    deliv_tgt_find = 1017,
    deliv_range = 1018,
    cursor_at = 1019,
    cursor_ct = 1020,
    cursor_freeze = 1021,
    cursor_freeze_light = 1022,
    cursor_insert = 1023,
    cursor_insert_light = 1024,
    cursor_reset = 1025,
}

---AN/APQ-120 radar controls + DSCG draw arguments (device 0 cockpit args).
---Mirrors the "radar_*" block of ARG_IDS in aircraft/f4e/module.py.
local RADAR_ARGS = {
    radar_grid = 334,
    radar_power = 336,
    radar_range = 337,
    radar_display = 338,
    radar_mode = 339,
    radar_gain_fine = 340,
    radar_gain_coarse = 341,
    radar_scan = 342,
    radar_pulse = 371,
    radar_track = 372,
    radar_meter_selector = 1001,
    radar_meter = 1002,
    radar_stab = 1004,
    radar_vc = 1005,
    radar_meter_switch = 1006,
    radar_maneuver = 1007,
    radar_aspect = 1008,
    radar_polar = 1009,
    radar_skin_track = 1010,
    radar_slew_x = 1011,
    radar_slew_y = 1012,
    radar_trigger = 1013,
    radar_elevation = 1014,
    radar_contrast = 1400,
    radar_cursor_rng = 1401,
    radar_brightness = 1402,
    radar_cursor_ofs = 1403,
    radar_screen_mode = 1404,
    radar_test = 1408,
    radar_challenge = 2508,
    radar_scale = 2672,
    radar_man_vc = 1407,
    radar_a2a = 2732,
    radar_hoj_lamp = 2877,
}

---AN/ARN-118 TACAN WSO control panel draw arguments.
local TACAN_ARGS = {
    tacan_ones_knob = 647,
    tacan_tens_knob = 648,
    tacan_volume = 649,
    tacan_mode_knob = 653,
    tacan_xy = 658,
    tacan_test = 659,
    tacan_command = 145,
}

---Resolve the directory containing this script for standalone offline tests.
---@return string|nil dir Directory path ending with a separator, or nil.
local function getModuleDir()
    if not (debug and debug.getinfo) then return nil end
    local ok, info = pcall(function() return debug.getinfo(1, "S") end)
    if not ok or type(info) ~= "table" or type(info.source) ~= "string" then return nil end
    if info.source:sub(1, 1) ~= "@" then return nil end
    return info.source:sub(2):match("^(.*[/\\])")
end

---Receive the shared utility table from the global export runner.
---@param sharedLib DcsGlassPadCommon Shared helpers from lua/lib/common.lua.
local function init(sharedLib)
    if type(sharedLib) == "table" then
        common = sharedLib
    end
end

---Return shared helpers, searching both installed DCS and source-repo layouts.
---@return DcsGlassPadCommon lib Shared helper table.
local function ensureCommon()
    if common then return common end
    local modDir = getModuleDir()
    if modDir then
        local sep = modDir:match("[/\\]$") or "\\"
        local candidates = {
            modDir .. ".." .. sep .. "lib" .. sep .. "common.lua",
            modDir .. ".." .. sep .. ".." .. sep .. ".." .. sep .. "lua" .. sep .. "lib" .. sep .. "common.lua",
        }
        for _, path in ipairs(candidates) do
            local ok, loaded = pcall(dofile, path)
            if ok and type(loaded) == "table" then
                common = loaded
                return common
            end
        end
    end
    error("DCS-GLASSPAD f4e module requires lib/common.lua.")
end

---Return true when DCS aircraft name matches the Heatblur F-4E.
---@param aircraftName string|nil Value of LoGetSelfData().Name.
---@return boolean matched True if this module handles the aircraft.
local function matches(aircraftName)
    return type(aircraftName) == "string" and string.find(aircraftName, "F%-4E") ~= nil
end

---Poll the navigation computer panel and emit changed/heartbeat UDP packets.
---@param ctx table Runner context.
---@param now number Current DCS model time in seconds.
---@param selfData table Table returned by LoGetSelfData().
local function poll(ctx, now, selfData)
    local lib = (ctx and ctx.common) or ensureCommon()
    if lib ~= nil then
        common = lib
    end
    local args = lib.readArgs(NAV_ARGS, MAIN_DEVICE_ID)
    for _, extra in ipairs({WEAPON_ARGS, RADAR_ARGS, TACAN_ARGS}) do
        local values = lib.readArgs(extra, MAIN_DEVICE_ID)
        if type(values) == "table" then
            for key, value in pairs(values) do
                args[key] = value
            end
        end
    end
    -- Digest is the argument vector itself: sendIfChanged already hashes it,
    -- so including `now` would force a send every frame.
    local digest = lib.encodeJsonValue(args)

    ctx.sendIfChanged("nav", digest, now, function()
        return {
            v = 1,
            module = MODULE_ID,
            aircraft = (selfData and selfData.Name) or "",
            channel = SEAT,
            seat = SEAT,
            t = now,
            args = args,
        }
    end)
end

return {
    id = MODULE_ID,
    init = init,
    matches = matches,
    poll = poll,
}
