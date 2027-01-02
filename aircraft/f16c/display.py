"""F-16C native 3-tile export for Windows Graphics Capture."""

import ctypes
import ctypes.wintypes
import logging
import threading
import time
from pathlib import Path

from backend import dcs_manager as manager
from backend.screen_capture import Win32DcsCapturer
from backend.viewport_stream import encode_bgra_to_png
from backend.vdd_manager import enumerate_monitors

logger = logging.getLogger(__name__)
PROFILE = "glasspad_f16c"


def plan(monitors):
    """Place the instrument gutter beyond an unoccupied edge of the primary."""
    main = next((m for m in monitors if m.is_primary), None)
    if not main:
        raise ValueError("Primary display not found")
    w, h = main.width, main.height
    tile = min(512, h // 3, w // 3)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        x, y = min(0, dx * tile), min(0, dy * tile)
        width, height = w + abs(dx) * tile, h + abs(dy) * tile
        if any(not m.is_primary and m.x < x + width and m.y < y + height
               and m.x + m.width > x and m.y + m.height > y for m in monitors):
            continue
        return dict(width=w, height=h, tile=tile, origin=[x, y], canvas=[width, height],
                    strip=[w if dx > 0 else 0, h if dy > 0 else 0], horizontal=bool(dy))
    raise ValueError("No free edge around the primary display. Use controls only.")


def monitor_script(cfg):
    w, h = cfg["width"], cfg["height"]
    width, height = cfg["canvas"]
    x, y = cfg["origin"]
    sx, sy = cfg["strip"]
    size = cfg["tile"]
    lines = [
        "name = 'GlassPad F-16C'",
        f"local ready = screen.width == {width} and screen.height == {height}",
        f"local w = ready and {w} or screen.width",
        f"local h = ready and {h} or screen.height",
        f"local x, y = ready and {-x} or 0, ready and {-y} or 0",
        "Viewports = { Center = { x=x, y=y, width=w, height=h,",
        "    viewDx=0, viewDy=0, aspect=w/h } }",
        "GU_MAIN_VIEWPORT = Viewports.Center",
        "UIMainView = Viewports.Center",
        f"if screen and screen.width and screen.height and screen.width >= {width} and screen.height >= {height} then",
        "if ready then",
    ]
    for name in ("LEFT_MFCD", "RIGHT_MFCD", "EHSI"):
        lines.append(f"    {name} = {{ x={sx}, y={sy}, width={size}, height={size} }}")
        if cfg["horizontal"]:
            sx += size
        else:
            sy += size
    return "\n".join(lines + ["end", "end", ""])


def legacy_script(cfg):
    """Before plugin migration the exact-size guard was the only guard."""
    lines = monitor_script(cfg).splitlines()
    return "\n".join([s for s in lines[:-1] if not s.startswith("if screen and")] + [""])


def layout(folder):
    return manager.edge_layout(folder, "f16c")


def profile_matches(folder, saved, expected):
    return manager.edge_matches(folder, "f16c", expected)


def configure(folder, enable):
    return manager.configure_edge(folder, "f16c", enable)


def adapt_display(folder):
    """Only migrate an already enabled GlassPad profile, and only outside DCS."""
    from backend.dcs_manager import get_active_monitor_setup_name, is_dcs_running

    saved = layout(folder)
    if not saved or get_active_monitor_setup_name(folder).lower() != PROFILE:
        return
    if not profile_matches(folder, saved, plan(enumerate_monitors())) and not is_dcs_running():
        configure(folder, True)
        logger.info("Adapted F-16C layout to the current displays")


def crop_tiles(frame, cfg):
    """Copy only three squares while the mapped WGC buffer is valid."""
    if [frame.width, frame.height] != cfg["canvas"]:
        return None
    x, y = cfg["strip"]
    size = cfg["tile"]
    data = frame.frame_buffer
    if cfg["horizontal"]:
        return b"".join(data[y:y+size, i:i+size].copy().tobytes()
                        for i in range(x, x+3*size, size))
    return data[y:y+3*size, x:x+size].copy().tobytes()


def mfd_insets(pixels, size):
    """Trim at most the fixed black bezel. Preserve the entire EHSI and active edge symbols."""
    import numpy as np

    pad = int(size * 0.035)
    screens = np.frombuffer(pixels, dtype=np.uint8).reshape(3, size, size, 4)
    for image in screens[:2]:
        border = (image[:pad], image[-pad:], image[:, :pad], image[:, -pad:])
        yield 0 if not pad or any(edge[:, :, :3].max() > 30 for edge in border) else pad


class WindowStrip:
    """Capture one window, including occluded and off-desktop pixels. Never grab the desktop."""

    def __init__(self, hwnd, cfg, fps):
        from windows_capture import WindowsCapture

        self.latest = None
        self.ready = threading.Event()
        self.closed = False
        self.started = time.monotonic()
        capture = WindowsCapture(window_hwnd=hwnd, cursor_capture=False, draw_border=False,
                                 minimum_update_interval=max(14, 440 // fps))

        @capture.event
        def on_frame_arrived(frame, control):
            self.latest = (time.monotonic(), crop_tiles(frame, cfg))
            self.ready.set()

        @capture.event
        def on_closed():
            self.closed = True
            self.ready.set()

        self.control = capture.start_free_threaded()
        # Keep Windows timer rounding from eating half of a 33 ms frame.
        self.precise = ctypes.windll.winmm.timeBeginPeriod(1) == 0

    def read(self, previous):
        # A browser request can land just before the next presentation. Wait
        # briefly for that frame instead of skipping a whole delivery interval.
        self.ready.clear()
        if self.latest and self.latest[1] is previous:
            self.ready.wait(0.010)
        return self.latest

    def close(self):
        try:
            if not self.control.is_finished():
                self.control.stop()
        except Exception:
            logger.debug("Window capture already stopped", exc_info=True)
        finally:
            if self.precise:
                ctypes.windll.winmm.timeEndPeriod(1)
                self.precise = False
            self.latest = None


class InstrumentFeed:
    def __init__(self, folder, fps=30):
        self.folder = Path(folder)
        self.capture = Win32DcsCapturer()
        self.fps = fps
        self.session = None
        self.source = None
        self.previous = None
        self.insets = (0, 0)
        self.cached = None
        self.next_check = 0

    def close(self):
        if self.session:
            self.session.close()
        self.session = self.source = self.previous = self.cached = None
        self.next_check = 0

    def check_window(self, *, align=False):
        from backend.dcs_manager import get_active_monitor_setup_name

        cfg = layout(self.folder)
        if not cfg or get_active_monitor_setup_name(self.folder).lower() != PROFILE:
            return "CHECK DISPLAY PROFILE"
        if "origin" not in cfg:
            return "REAPPLY DISPLAY EXPORT"
        window = self.capture.find_dcs_client_rect()
        if not window:
            return "WAITING FOR DCS"
        hwnd, pid, rect = window
        if [rect.width, rect.height] != cfg["canvas"]:
            return "CHECK DCS RESOLUTION"
        try:
            current = plan(enumerate_monitors())
        except ValueError:
            return "NO FREE DISPLAY EDGE"
        if not profile_matches(self.folder, cfg, current):
            return "DISPLAY CHANGED - RESTART DCS"
        tx, ty = cfg["origin"]
        if (rect.x, rect.y) != (tx, ty):
            if align:
                user = ctypes.windll.user32
                bounds = ctypes.wintypes.RECT()
                handle = ctypes.c_void_p(hwnd)
                if user.GetWindowRect(handle, ctypes.byref(bounds)):
                    user.SetWindowPos(handle, None, bounds.left+tx-rect.x, bounds.top+ty-rect.y,
                                      0, 0, 0x0015)
            return "CHECK WINDOW POSITION"
        return hwnd, pid, cfg

    def frame(self):
        now = time.monotonic()
        if now >= self.next_check or self.cached is None or self.cached[0] != self.folder:
            result = self.check_window()
            if isinstance(result, str):
                self.close()
                return result
            self.cached = (self.folder, result)
            self.next_check = now + 0.8
        hwnd, pid, cfg = self.cached[1]
        if self.source != (hwnd, pid, cfg):
            self.close()
            try:
                self.session = WindowStrip(hwnd, cfg, self.fps)
            except Exception:  # native binding also raises plain Exception on HWND teardown
                logger.warning("Could not start Windows Graphics Capture", exc_info=True)
                return "CHECK WINDOW CAPTURE"
            self.source = (hwnd, pid, cfg)
        session = self.session
        latest = session.read(self.previous)
        if session.closed or now - (latest[0] if latest else session.started) > 2:
            self.close()
            return "VIDEO TIMEOUT"
        if not latest:
            return "STARTING VIDEO"
        pixels = latest[1]
        if pixels is None:
            return "CHECK DCS WINDOW SIZE"
        if self.previous == pixels:
            self.previous = pixels
            return "unchanged"
        self.previous = pixels
        size = cfg["tile"]
        self.insets = tuple(mfd_insets(pixels, size))
        return encode_bgra_to_png(size, size*3, pixels)


def describe(folder, lang):
    """Read-only launcher diagnostics."""
    from backend.dcs_manager import get_active_monitor_setup_name, is_dcs_running
    zh = lang == "zh"
    monitors = enumerate_monitors()
    cfg = plan(monitors)
    x, y = cfg["origin"]
    side = 3 if y else 2 if cfg["horizontal"] else 1 if x else 0
    edge = (["右", "左", "下", "上"] if zh else ["right", "left", "below", "above"])[side]
    lines = []
    for m in monitors:
        label = ("主屏" if zh else "Primary") if m.is_primary else ("副屏" if zh else "Secondary")
        lines.append(f"{label}   {m.width} × {m.height}   ({m.x}, {m.y})")
    w, h = cfg["canvas"]
    n = cfg["tile"]
    lines.append(f"\nDCS   {w} × {h}\nMFD × 2 + EHSI   {n} × {n}   ({edge})")
    on = get_active_monitor_setup_name(folder).lower() == PROFILE
    if not on:
        status = "未启用。关闭 DCS，选择显示器导出并应用。" if zh else "Inactive. Close DCS and apply Display Export."
    elif not profile_matches(folder, layout(folder), cfg):
        status = "布局已变。退出 DCS 后重新应用显示器导出。" if zh else "Layout changed. Close DCS and reapply Display Export."
    elif is_dcs_running():
        result = InstrumentFeed(folder).check_window()
        if isinstance(result, str):
            status = ("请检查 DCS 窗口 " if zh else "") + result
        else:
            status = "窗口位置和尺寸匹配。请在座舱中检查视频。" if zh else "Window geometry matches. Check video in the cockpit."
    else:
        status = "布局匹配。DCS 未运行，尚未检查画面。" if zh else "Layout matches. DCS is closed. Video not verified."
    return "\n".join(lines) + "\n\n" + status
