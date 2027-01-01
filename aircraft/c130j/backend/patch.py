"""Declarative DCS game-patch specification for the C-130J-30 CNI-MU.

The core ``backend.dcs_manager`` owns reading, writing, backing up, and UAC
elevation for this patch target; this module only supplies the path, markers,
Lua snippet, and target validation rule.
"""

from __future__ import annotations

from pathlib import Path

from backend.aircraft_base import GamePatchSpec

# Relative path inside a DCS World installation directory.
REL_DEFS_PATH = Path("Mods") / "aircraft" / "C130J" / "Cockpit" / "Scripts" / "CNI_MU" / "definitions.lua"

# Module-scoped markers matching aircraft/c130j/tools/patch_dcs_c130j.bat.
PATCH_START_MARKER = "-- >>> DCS-GLASSPAD MODULE:c130j PATCH START >>>"
PATCH_END_MARKER = "-- <<< DCS-GLASSPAD MODULE:c130j PATCH END <<<"
NO_EOF_NL_TAG = "-- [dcs-glasspad:c130j:no-eof-nl]"

# Pure Lua 5.1 patch appended at EOF of CNI_MU/definitions.lua.
LUA_PATCH_BLOCK = f"""{PATCH_START_MARKER}
---Encodes CNI-MU ceStringPoly font/invert/toggle metadata into standard GUIDs.
---Leaves cni_title, cni_scratchpad, element order, and random 80-bit tails intact.

__dcs_glasspad_seq = 0
__dcs_glasspad_str_els = __dcs_glasspad_str_els or setmetatable({{}}, {{ __mode = "k" }})
__dcs_glasspad_orig_CreateElement = __dcs_glasspad_orig_CreateElement or CreateElement
__dcs_glasspad_orig_Add = __dcs_glasspad_orig_Add or Add

local __dcs_glasspad_guid_pat =
    "^%{{?[0-9a-fA-F]+%-[0-9a-fA-F]+%-([0-9a-fA-F]+%-[0-9a-fA-F]+%-[0-9a-fA-F]+)%}}?$"

---Check whether a ceStringPoly element represents an active toggle variant.
---@param el any DCS ceStringPoly element object
---@param is_large boolean True when the element uses LARGE_FONT_CNI
---@return boolean
local function __dcs_glasspad_is_toggle_on(el, is_large)
    local ctrls = el.controllers
    if type(ctrls) == "table" then
        for i = 1, #ctrls do
            local entry = ctrls[i]
            if type(entry) == "table" and type(entry[1]) == "string" then
                if entry[1]:sub(-3) == "_on" then
                    return true
                end
            end
        end
    end
    -- add_cni_toggle() parents left_on/right_on (large) and left_off/right_off (small).
    return el.parent_element ~= nil and is_large
end

---Wrap DCS CreateElement() to track ceStringPoly objects without mutating userdata.
---@param kind string Element class name (e.g. "ceStringPoly", "ceSimple")
---@return any
function CreateElement(kind)
    local obj = __dcs_glasspad_orig_CreateElement(kind)
    if kind == "ceStringPoly" and obj ~= nil then
        __dcs_glasspad_str_els[obj] = true
    end
    return obj
end

---Stamp {{C130CA5E-<F><IDX3>-<tail>}} onto each ceStringPoly before Add().
---@param el any DCS indicator element object
local function __dcs_glasspad_stamp_element(el)
    local seq = __dcs_glasspad_seq
    __dcs_glasspad_seq = seq + 1

    local name = el.name
    if type(name) ~= "string" or name == "cni_title" or name == "cni_scratchpad" then
        return
    end

    local tail = name:match(__dcs_glasspad_guid_pat)
    if not tail then
        return
    end

    local sd = el.stringdefs
    local is_large = (sd == LARGE_FONT_CNI)
        or (type(sd) == "table" and type(sd[1]) == "number" and sd[1] > 0.0052)
    local is_invert = (el.material == "cni_font_green_invert")
    local is_on = __dcs_glasspad_is_toggle_on(el, is_large)

    local flags = 0
    if is_invert then flags = flags + 1 end
    if is_large then flags = flags + 2 end
    if is_on then flags = flags + 4 end

    el.name = string.format("{{C130CA5E-%X%03X-%s}}", flags, seq % 4096, tail)
end

---Wrap DCS Add() safely so unexpected element fields never break cockpit rendering.
---@param el any DCS indicator element object
function Add(el)
    if el ~= nil and __dcs_glasspad_str_els[el] then
        pcall(__dcs_glasspad_stamp_element, el)
    end
    return __dcs_glasspad_orig_Add(el)
end
{PATCH_END_MARKER}"""


def validate_c130j_definitions(content: str) -> None:
    """Confirm that target file text resembles C-130J ``CNI_MU/definitions.lua``.

    Args:
        content: Raw ISO-8859-1 decoded text of the target file.

    Raises:
        ValueError: If expected CNI-MU helper definitions are missing.
    """
    if "function add_cni_el" not in content or "function add_cni_toggle" not in content:
        raise ValueError(
            "Target file does not look like DCS C-130J CNI_MU/definitions.lua "
            "(missing add_cni_el / add_cni_toggle)."
        )


C130J_GAME_PATCH = GamePatchSpec(
    relative_path=REL_DEFS_PATH,
    start_marker=PATCH_START_MARKER,
    end_marker=PATCH_END_MARKER,
    no_eof_nl_tag=NO_EOF_NL_TAG,
    lua_block=LUA_PATCH_BLOCK,
    validate_target=validate_c130j_definitions,
)
