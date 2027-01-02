"""Only named F-16C controls can issue clickable actions. Never accept raw device IDs."""
from math import isfinite

MOMENTARY = {
    **{side + str(i): (device, 3000 + i, 1)
       for side, device in (("L", 24), ("R", 25)) for i in range(1, 21)},
    **{"digit" + str(i): (17, 3002 + i, 1) for i in range(10)},
    "M": (28, 3001, 1),
}
for key, command in {
    "COM1": 3012, "COM2": 3013, "IFF": 3014, "LIST": 3015, "ENTR": 3016,
    "RCL": 3017, "AA": 3018, "AG": 3019, "WX": 3024, "flirUp": 3025,
    "flirDown": 3026, "warn": 3029, "dedUp": 3030, "dedDown": 3031,
    "RTN": 3032, "SEQ": 3033, "UP": 3034, "DOWN": 3035,
}.items():
    value = -1 if key in ("flirDown", "warn", "dedDown", "RTN", "DOWN") else 1
    MOMENTARY[key] = (17, command, value)

LATCHED = {
    **{"roll" + str(i): (2, 3014, 2-i) for i in range(1, 4)},
    **{"master" + str(i): (19, 3002, 2-i) for i in range(1, 4)},
    "pitch1": (2, 3013, 1), "pitch2": (2, 3032, -1), "pitch3": (2, 3012, -1),
    "laser1": (22, 3004, 1), "laser2": (22, 3004, 0),
    "wing": (4, 3005, 0.4), "center": (4, 3005, 0.5),
    "gainUp": (17, 3027, 1), "gainMid": (17, 3027, 0), "gainDown": (17, 3027, -1),
    "driftOn": (17, 3028, 1), "driftOff": (17, 3028, 0),
}
AXES = {"depr": 3020, "cont": 3021, "sym": 3022, "brt": 3023}


def dispatch(msg, send, held):
    """Translate an allowlisted primitive event into a cockpit action.

    Args:
        msg: Panel message with a named key and an action or bounded axis value.
        send: Bridge callback accepting device, command and value.
        held: Per-client keys that still need a release on disconnect.

    Invalid inputs are ignored. A maintained detent stays selected after lift.
    """
    key = msg.get("key")
    if not isinstance(key, str):
        return
    if msg.get("type") == "axis" and key in AXES:
        v = msg.get("value")
        if type(v) in (int, float) and 0 <= v <= 1 and isfinite(v):
            send(17, AXES[key], round(v, 4))
    elif msg.get("type") == "f16c":
        if msg.get("action") == "press":
            if key in LATCHED:
                send(*LATCHED[key])
            elif key in MOMENTARY and send(*MOMENTARY[key]):
                held.add(key)
        elif msg.get("action") == "release" and key in held:
            held.discard(key)
            send(*MOMENTARY[key][:2], 0)
