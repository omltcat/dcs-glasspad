"""High-DPI, bilingual (EN / 中文) tkinter launcher for DCS GlassPad.

Replaces the raw console window with a compact desktop manager that:
- Auto-starts the FastAPI/Uvicorn server in a background thread (with Start/Stop).
- Shows copyable browser/tablet LAN URL and live DCS connection/export mode status.
- Selects the active DCS module (determining which page the server supplies).
- Auto-detects DCS World & Saved Games paths and active toggle-highlight mode.
- Switches cleanly between ``None``, ``Display Export``, and ``Game Patch``.
- Supports one-click ``Uninstall All``.
"""

from __future__ import annotations

import asyncio
import logging
import re
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

import uvicorn

from backend.app import _detect_lan_ips, create_app
from backend.config import (
    APP_ICON_ICO,
    APP_ICON_PNG,
    DEFAULT_CONFIG_PATH,
    DEFAULT_VDD_VIEWPORT_HEIGHT,
    DEFAULT_VDD_VIEWPORT_WIDTH,
    RuntimeSettings,
    UiPreferences,
    enable_high_dpi,
    load_runtime_settings,
    load_ui_preferences,
    save_ui_preferences,
)
from backend.dcs_manager import (
    DcsInstallStatus,
    apply_export_mode,
    apply_vdd_graphics_options,
    capture_folders,
    detect_dcs_install_dirs,
    detect_saved_games_dirs,
    inspect_dcs_status,
    install_display_export,
    is_vdd_display_export_installed,
    prepare_reshade,
    restore_vdd_graphics_options,
    uninstall_all,
    uninstall_display_export,
)
from backend.i18n import STRINGS
from backend.registry import get_aircraft, list_aircraft, resolve_aircraft_id
from backend.vdd_manager import (
    VddStatus,
    disable_vdd_monitor,
    enable_vdd_monitor,
    inspect_vdd_status,
    is_dcs_running,
    uninstall_vdd_driver,
)

logger = logging.getLogger(__name__)

# Matches inline markdown links like [GitHub Repo](https://...) in localized footer text.
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")


class ServerController:
    """Runs FastAPI/Uvicorn inside a daemon thread with clean start/stop control."""

    def __init__(
        self,
        settings: RuntimeSettings,
        active_aircraft: str,
        *,
        live_feed: bool = False,
        saved_games_dir: Path | None = None,
    ) -> None:
        """Initialize the controller without starting the server yet.

        Args:
            settings: Network host, port, and DCS UDP settings.
            active_aircraft: Initial aircraft ID determining which page ``/`` serves.
            live_feed: Initial live viewport feed toggle state.
            saved_games_dir: Optional DCS Saved Games folder for display probing and streaming.
        """
        self.settings = settings
        self._active_aircraft = resolve_aircraft_id(active_aircraft)
        self._live_feed = bool(live_feed)
        self._saved_games_dir = saved_games_dir
        self._thread: threading.Thread | None = None
        self._server: uvicorn.Server | None = None
        self._fastapi_app: Any = None
        self._lock = threading.Lock()
        self._started_event = threading.Event()
        self._error: str | None = None

    def set_live_feed(self, enabled: bool) -> None:
        """Enable or disable live viewport streaming on the running backend."""
        new_val = bool(enabled)
        self._live_feed = new_val
        app = self._fastapi_app
        if app is not None and hasattr(app.state, "set_live_feed"):
            app.state.set_live_feed(new_val)

    def refresh_saved_games(self, saved_games_dir: Path) -> None:
        """Update the Saved Games path used by aircraft probes and live viewport streaming."""
        self._saved_games_dir = saved_games_dir
        app = self._fastapi_app
        if app is None:
            return
        bridge = getattr(app.state, "bridge", None)
        if bridge is not None:
            bridge.refresh_saved_games(saved_games_dir)
        streamer = getattr(app.state, "streamer", None)
        if streamer is not None:
            streamer.refresh_config(saved_games_dir)

    @property
    def active_aircraft(self) -> str:
        """Currently selected aircraft ID served by the FastAPI backend."""
        return self._active_aircraft

    def set_active_aircraft(self, aircraft_id: str) -> None:
        """Switch the active aircraft served on ``/`` immediately (even while running).

        Args:
            aircraft_id: Registered aircraft identifier.

        Raises:
            ValueError: If ``aircraft_id`` is not registered.
        """
        resolved = resolve_aircraft_id(aircraft_id)
        self._active_aircraft = resolved
        if self._fastapi_app is not None and hasattr(self._fastapi_app.state, "set_active_aircraft"):
            self._fastapi_app.state.set_active_aircraft(resolved)

    @property
    def is_running(self) -> bool:
        """True while the background Uvicorn thread is alive and serving."""
        return self._thread is not None and self._thread.is_alive()

    @property
    def last_error(self) -> str | None:
        """Most recent startup error message, if any."""
        return self._error

    @property
    def bridge(self) -> Any | None:
        """Active ``DcsUdpBridge`` instance for polling live DCS status."""
        if self._fastapi_app is None:
            return None
        return getattr(self._fastapi_app.state, "bridge", None)

    def start(self) -> None:
        """Start FastAPI/Uvicorn in a dedicated background thread if not running."""
        with self._lock:
            if self.is_running:
                return
            self._error = None
            self._started_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="uvicorn-bg", daemon=True)
            self._thread.start()

    def _run_loop(self) -> None:
        """Create an isolated asyncio event loop and serve until ``stop()`` is called."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            self._fastapi_app = create_app(self.settings, active_aircraft=self._active_aircraft)
            if hasattr(self._fastapi_app.state, "set_live_feed"):
                self._fastapi_app.state.set_live_feed(self._live_feed)
            if self._saved_games_dir is not None:
                bridge = getattr(self._fastapi_app.state, "bridge", None)
                if bridge is not None:
                    bridge.refresh_saved_games(self._saved_games_dir)
                streamer = getattr(self._fastapi_app.state, "streamer", None)
                if streamer is not None:
                    streamer.refresh_config(self._saved_games_dir)
            # log_config=None avoids Uvicorn touching sys.stdout/sys.stderr when
            # packaged as a PyInstaller --windowed executable (where both are None).
            cfg = uvicorn.Config(
                self._fastapi_app,
                host=self.settings.http_host,
                port=self.settings.http_port,
                reload=False,
                log_config=None,
                access_log=False,
            )
            server = uvicorn.Server(cfg)
            self._server = server
            self._started_event.set()
            loop.run_until_complete(server.serve())
        except Exception as exc:
            self._error = str(exc)
            logger.error("Server failed: %s", exc)
        finally:
            self._server = None
            self._started_event.set()
            try:
                loop.close()
            except Exception:
                pass

    def stop(self, timeout: float = 4.0) -> None:
        """Signal Uvicorn to shut down gracefully and join the background thread.

        Args:
            timeout: Maximum seconds to wait for clean exit.
        """
        with self._lock:
            server = self._server
            thread = self._thread
        if server is not None:
            server.should_exit = True
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        with self._lock:
            self._thread = None
            self._server = None


class GlassPadLauncherApp:
    """Bilingual, high-DPI ``tkinter``/``ttk`` launcher and DCS mode manager."""

    def __init__(
        self,
        root: tk.Tk,
        config_path: Path | None = None,
        *,
        aircraft_id: str | None = None,
        auto_start: bool = True,
    ) -> None:
        """Build the launcher UI, inspect DCS paths, and optionally start the server.

        Args:
            root: Root ``tk.Tk`` window (created after ``enable_high_dpi()``).
            config_path: Optional explicit ``config.ini`` path.
            aircraft_id: Optional aircraft ID overriding ``config.ini`` at startup.
            auto_start: When True, starts the FastAPI server immediately on launch.
        """
        self.root = root
        self.config_path = Path(config_path).resolve() if config_path is not None else DEFAULT_CONFIG_PATH
        self.settings = load_runtime_settings(config_path)
        self.prefs = load_ui_preferences(self.config_path)
        self.lang = self.prefs.language if self.prefs.language in ("en", "zh") else "en"
        self._aircraft_list = list_aircraft()
        self._selected_aircraft_id = resolve_aircraft_id(
            aircraft_id or self.prefs.selected_aircraft or self.settings.default_aircraft
        )

        # Compute crisp DPI scaling factors from actual monitor DPI.
        dpi = float(self.root.winfo_fpixels("1i"))
        self.scale = max(1.0, dpi / 96.0)
        self.root.tk.call("tk", "scaling", dpi / 72.0)

        self.server = ServerController(
            self.settings,
            active_aircraft=self._selected_aircraft_id,
            live_feed=self.prefs.live_feed
            and (self._native_capture() or self.prefs.use_virtual_display),
        )

        self._dcs_candidates: list[Path] = []
        self._sg_candidates: list[Path] = []
        self._current_status: DcsInstallStatus | None = None
        self._wrap_labels: list[tk.Label] = []
        self._busy = False
        self._closed = False
        self._fit_pending = False
        self._copied_after_id: str | None = None
        self._icon_photo: tk.PhotoImage | None = None

        self._apply_window_icon()
        self._configure_styles()
        self._init_variables()
        self._build_ui()
        self._discover_paths()
        self._apply_language()
        self.refresh_status(sync_radio=True)
        self._fit_window_to_content()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(400, self._poll_server_status)

        if auto_start:
            self.start_server()

    def _apply_window_icon(self) -> None:
        """Apply the GlassPad logo to the window corner, dialogs, and Windows taskbar."""
        if sys.platform == "win32" and APP_ICON_ICO.is_file():
            try:
                # Set both root's own icon (ICON_SMALL/ICON_BIG) and default for child dialogs.
                self.root.iconbitmap(str(APP_ICON_ICO))
                self.root.iconbitmap(default=str(APP_ICON_ICO))
                return
            except tk.TclError as exc:
                logger.debug("Could not load ICO window icon: %s", exc)
        if APP_ICON_PNG.is_file():
            try:
                self._icon_photo = tk.PhotoImage(file=str(APP_ICON_PNG))
                self.root.iconphoto(True, self._icon_photo)
            except tk.TclError as exc:
                logger.debug("Could not load PNG window icon: %s", exc)

    def _px(self, base: float) -> int:
        """Scale a logical 96-DPI pixel size to the active monitor DPI."""
        return max(1, int(round(base * self.scale)))

    def _t(self, key: str, **kwargs: Any) -> str:
        """Look up a localized UI string, allowing the active aircraft to override copy."""
        meta = get_aircraft(self._selected_aircraft_id).metadata
        aircraft_override = meta.mode_info.get(self.lang, {}).get(key)
        template = aircraft_override or STRINGS[self.lang].get(key, STRINGS["en"].get(key, key))
        return template.format(**kwargs) if kwargs else template

    def _ui_font_family(self) -> str:
        """Choose the cleanest installed font family for EN/中文 text on Windows."""
        if sys.platform == "win32":
            return "Microsoft YaHei UI" if self.lang == "zh" else "Segoe UI"
        return "TkDefaultFont"

    def _configure_styles(self) -> None:
        """Configure DPI-scaled fonts and native ``ttk`` widget styling."""
        fam = self._ui_font_family()
        self.font_title = (fam, 14, "bold")
        self.font_section = (fam, 10, "bold")
        self.font_body = (fam, 9)
        self.font_body_bold = (fam, 9, "bold")
        self.font_small = (fam, 8)
        self.font_link = (fam, 9, "underline")
        self.font_mono = ("Consolas" if sys.platform == "win32" else "TkFixedFont", 9)

        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        elif "clam" in style.theme_names():
            style.theme_use("clam")

        style.configure(".", font=self.font_body)
        style.configure("TLabelframe.Label", font=self.font_section)
        style.configure("Header.TLabel", font=self.font_title)
        style.configure("Sub.TLabel", font=self.font_small, foreground="#555e6b")
        style.configure("Credit.TLabel", font=self.font_body, foreground="#555e6b")
        style.configure("Link.TLabel", font=self.font_link, foreground="#0969da")
        style.configure("StatusBold.TLabel", font=self.font_body_bold)
        style.configure("Accent.TButton", font=self.font_body_bold, padding=(self._px(12), self._px(5)))
        style.configure("TButton", padding=(self._px(10), self._px(4)))
        style.configure("TRadiobutton", font=self.font_body)

    def _init_variables(self) -> None:
        """Create Tk control variables for paths, mode selection, and display text."""
        self.var_sg_dir = tk.StringVar()
        self.var_dcs_dir = tk.StringVar()
        self.var_module = tk.StringVar(
            value=get_aircraft(self._selected_aircraft_id).metadata.display_name
        )
        self.var_selected_mode = tk.StringVar(value="none")
        self.var_use_vdd = tk.BooleanVar(value=self.prefs.use_virtual_display)
        self.var_vdd_auto_off = tk.BooleanVar(value=self.prefs.vdd_auto_toggle)
        self.var_live_feed = tk.BooleanVar(value=self.prefs.live_feed)
        self._vdd_status: VddStatus | None = None
        self.var_lan_url = tk.StringVar(value=self._primary_lan_url())

    def _primary_lan_url(self) -> str:
        """Return the best URL for connecting a browser or tablet on the same LAN."""
        host = self.settings.http_host
        if host in ("0.0.0.0", "::", ""):
            ips = _detect_lan_ips()
            if ips:
                return f"http://{ips[0]}:{self.settings.http_port}"
            return f"http://127.0.0.1:{self.settings.http_port}"
        return f"http://{host}:{self.settings.http_port}"

    def _build_ui(self) -> None:
        """Construct the responsive, DPI-scaled launcher window layout."""
        pad = self._px(10)
        gap = self._px(6)

        # Height is computed dynamically by _fit_window_to_content() for EN/中文 and active panels.
        self.root.minsize(self._px(650), self._px(1))
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        main = ttk.Frame(self.root, padding=pad)
        main.grid(row=0, column=0, sticky="nsew")
        main.columnconfigure(0, weight=1)

        # --- Header ---
        header = ttk.Frame(main)
        header.grid(row=0, column=0, sticky="ew", pady=(0, gap))
        header.columnconfigure(0, weight=1)

        title_box = ttk.Frame(header)
        title_box.grid(row=0, column=0, sticky="w")
        self.lbl_title = ttk.Label(title_box, style="Header.TLabel")
        self.lbl_title.grid(row=0, column=0, sticky="w")
        cfg_name = self.settings.config_path.name if self.settings.config_path else ""
        self._cfg_label_name = cfg_name
        self.lbl_subtitle = ttk.Label(title_box, style="Sub.TLabel")
        self.lbl_subtitle.grid(row=1, column=0, sticky="w")

        self.btn_lang = ttk.Button(header, width=6, command=self._toggle_language)
        self.btn_lang.grid(row=0, column=1, sticky="e", padx=(gap, 0))

        # --- Section 1: Server & iPad Connection ---
        self.frm_server = ttk.LabelFrame(main, padding=gap)
        self.frm_server.grid(row=1, column=0, sticky="ew", pady=(0, gap))
        self.frm_server.columnconfigure(1, weight=1)

        status_row = ttk.Frame(self.frm_server)
        status_row.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, self._px(6)))
        status_row.columnconfigure(1, weight=1)

        self.dot_server = tk.Canvas(
            status_row,
            width=self._px(12),
            height=self._px(12),
            highlightthickness=0,
            bd=0,
        )
        self.dot_server.grid(row=0, column=0, sticky="w", padx=(0, self._px(6)))
        self._dot_id = self.dot_server.create_oval(1, 1, self._px(11), self._px(11), fill="#888888", outline="")

        self.lbl_server_status = ttk.Label(status_row, style="StatusBold.TLabel")
        self.lbl_server_status.grid(row=0, column=1, sticky="w")

        self.btn_toggle_server = ttk.Button(status_row, command=self._on_toggle_server)
        self.btn_toggle_server.grid(row=0, column=2, sticky="e")

        self.lbl_url = ttk.Label(self.frm_server)
        self.lbl_url.grid(row=1, column=0, sticky="w", padx=(0, self._px(6)))

        self.ent_url = ttk.Entry(self.frm_server, textvariable=self.var_lan_url, state="readonly", font=self.font_mono)
        self.ent_url.grid(row=1, column=1, sticky="ew", padx=(0, self._px(6)))

        self.btn_copy_url = ttk.Button(self.frm_server, command=self._on_copy_url)
        self.btn_copy_url.grid(row=1, column=2, sticky="e", padx=(0, self._px(4)))

        self.btn_open_url = ttk.Button(self.frm_server, command=self._on_open_url)
        self.btn_open_url.grid(row=1, column=3, sticky="e")

        self.lbl_dcs_link = ttk.Label(self.frm_server, style="Sub.TLabel")
        self.lbl_dcs_link.grid(row=2, column=0, columnspan=4, sticky="w", pady=(self._px(6), 0))

        # --- Section 2: DCS Setup & Module ---
        self.frm_setup = ttk.LabelFrame(main, padding=gap)
        self.frm_setup.grid(row=2, column=0, sticky="ew")
        self.frm_setup.columnconfigure(1, weight=1)

        self.lbl_sg = ttk.Label(self.frm_setup)
        self.lbl_sg.grid(row=0, column=0, sticky="w", padx=(0, self._px(6)), pady=(0, self._px(5)))
        self.cmb_sg = ttk.Combobox(self.frm_setup, textvariable=self.var_sg_dir)
        self.cmb_sg.grid(row=0, column=1, sticky="ew", padx=(0, self._px(6)), pady=(0, self._px(5)))
        self.cmb_sg.bind("<<ComboboxSelected>>", lambda _e: self._on_path_changed())
        self.cmb_sg.bind("<FocusOut>", lambda _e: self._on_path_changed())
        self.btn_browse_sg = ttk.Button(self.frm_setup, command=self._on_browse_sg)
        self.btn_browse_sg.grid(row=0, column=2, sticky="e", pady=(0, self._px(5)))

        self.lbl_dcs = ttk.Label(self.frm_setup)
        self.lbl_dcs.grid(row=1, column=0, sticky="w", padx=(0, self._px(6)), pady=(0, self._px(6)))
        self.cmb_dcs = ttk.Combobox(self.frm_setup, textvariable=self.var_dcs_dir)
        self.cmb_dcs.grid(row=1, column=1, sticky="ew", padx=(0, self._px(6)), pady=(0, self._px(6)))
        self.cmb_dcs.bind("<<ComboboxSelected>>", lambda _e: self._on_path_changed())
        self.cmb_dcs.bind("<FocusOut>", lambda _e: self._on_path_changed())
        self.btn_browse_dcs = ttk.Button(self.frm_setup, command=self._on_browse_dcs)
        self.btn_browse_dcs.grid(row=1, column=2, sticky="e", pady=(0, self._px(6)))

        ttk.Separator(self.frm_setup, orient="horizontal").grid(
            row=2, column=0, columnspan=3, sticky="ew", pady=(0, self._px(6))
        )

        self.lbl_module = ttk.Label(self.frm_setup)
        self.lbl_module.grid(row=3, column=0, sticky="w", padx=(0, self._px(6)), pady=(0, self._px(6)))
        self.cmb_module = ttk.Combobox(
            self.frm_setup,
            textvariable=self.var_module,
            values=[m.metadata.display_name for m in self._aircraft_list],
            state="readonly",
        )
        self.cmb_module.grid(row=3, column=1, columnspan=2, sticky="ew", pady=(0, self._px(6)))
        self.cmb_module.bind("<<ComboboxSelected>>", lambda _e: self._on_module_changed())

        self.lbl_detected_title = ttk.Label(self.frm_setup)
        self.lbl_detected_title.grid(row=4, column=0, sticky="w", padx=(0, self._px(6)), pady=(0, self._px(6)))
        self.lbl_detected_val = ttk.Label(self.frm_setup, style="StatusBold.TLabel")
        self.lbl_detected_val.grid(row=4, column=1, columnspan=2, sticky="w", pady=(0, self._px(6)))

        self.lbl_choose_mode = ttk.Label(self.frm_setup, style="StatusBold.TLabel")
        self.lbl_choose_mode.grid(row=5, column=0, columnspan=3, sticky="w", pady=(0, self._px(4)))

        radio_row = ttk.Frame(self.frm_setup)
        radio_row.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(0, self._px(6)))
        self.rb_none = ttk.Radiobutton(
            radio_row, variable=self.var_selected_mode, value="none", command=self._update_mode_info
        )
        self.rb_none.grid(row=0, column=0, sticky="w", padx=(0, self._px(14)))
        self.rb_display = ttk.Radiobutton(
            radio_row, variable=self.var_selected_mode, value="display_export", command=self._update_mode_info
        )
        self.rb_display.grid(row=0, column=1, sticky="w", padx=(0, self._px(14)))
        self.rb_patch = ttk.Radiobutton(
            radio_row, variable=self.var_selected_mode, value="game_patch", command=self._update_mode_info
        )
        self.rb_patch.grid(row=0, column=2, sticky="w")

        # Details / implications box (switches to amber highlight for "None" mode).
        self.info_frame = tk.Frame(
            self.frm_setup,
            bd=1,
            relief="solid",
            highlightthickness=0,
            padx=self._px(10),
            pady=self._px(8),
        )
        self.info_frame.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(0, self._px(8)))
        self.info_frame.columnconfigure(0, weight=1)

        self.lbl_mode_info = tk.Label(
            self.info_frame,
            anchor="w",
            justify="left",
            font=self.font_body,
            wraplength=self._px(600),
        )
        self.lbl_mode_info.grid(row=0, column=0, sticky="ew")
        self._wrap_labels.append(self.lbl_mode_info)
        self.info_frame.bind("<Configure>", self._on_info_resize)

        # Optional off-screen Virtual Display controls (shown for Display Export).
        self.frm_vdd = ttk.Frame(self.frm_setup)
        self.frm_vdd.grid(row=8, column=0, columnspan=3, sticky="ew", pady=(0, self._px(8)))
        self.frm_vdd.columnconfigure(0, weight=1)

        vdd_checks = ttk.Frame(self.frm_vdd)
        vdd_checks.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.chk_use_vdd = ttk.Checkbutton(
            vdd_checks, variable=self.var_use_vdd, command=self._on_vdd_pref_changed
        )
        self.chk_use_vdd.grid(row=0, column=0, sticky="w", padx=(0, self._px(14)))
        self.chk_vdd_auto_off = ttk.Checkbutton(
            vdd_checks, variable=self.var_vdd_auto_off, command=self._on_vdd_pref_changed
        )
        self.chk_vdd_auto_off.grid(row=0, column=1, sticky="w", padx=(0, self._px(14)))

        self.chk_live_feed = ttk.Checkbutton(
            vdd_checks, variable=self.var_live_feed, command=self._on_vdd_pref_changed
        )
        self.chk_live_feed.grid(row=0, column=2, sticky="w")

        self.lbl_vdd_status = ttk.Label(self.frm_vdd, style="Sub.TLabel")
        self.lbl_vdd_status.grid(row=1, column=0, sticky="w", pady=(self._px(3), 0))
        vdd_btns = ttk.Frame(self.frm_vdd)
        vdd_btns.grid(row=1, column=1, sticky="e", padx=(self._px(6), 0), pady=(self._px(3), 0))
        self.btn_vdd_toggle = ttk.Button(vdd_btns, command=self._on_toggle_vdd)
        self.btn_vdd_toggle.grid(row=0, column=0, sticky="e")
        self.btn_vdd_remove = ttk.Button(vdd_btns, command=self._on_remove_vdd)
        self.btn_vdd_remove.grid(row=0, column=1, sticky="e", padx=(self._px(6), 0))

        rs = ttk.Frame(self.frm_setup)
        rs.grid(row=9, column=0, columnspan=3, sticky="ew", pady=(0, gap))
        rs.columnconfigure(0, weight=1)
        ttk.Label(rs, text="ReShade · DX11").grid(row=0, column=0, sticky="w")
        self.rs_add = ttk.Button(rs, command=lambda: self._reshade(True))
        self.rs_add.grid(row=0, column=1)
        self.rs_remove = ttk.Button(rs, command=lambda: self._reshade(False))
        self.rs_remove.grid(row=0, column=2, padx=(gap, 0))

        btn_row = ttk.Frame(self.frm_setup)
        btn_row.grid(row=10, column=0, columnspan=3, sticky="ew")
        btn_row.columnconfigure(2, weight=1)

        self.btn_apply = ttk.Button(btn_row, style="Accent.TButton", command=self._on_apply_mode)
        self.btn_apply.grid(row=0, column=0, sticky="w", padx=(0, self._px(6)))

        self.btn_refresh = ttk.Button(btn_row, command=lambda: self.refresh_status(sync_radio=False))
        self.btn_refresh.grid(row=0, column=1, sticky="w")

        self.btn_uninstall = ttk.Button(btn_row, command=self._on_uninstall_all)
        self.btn_uninstall.grid(row=0, column=3, sticky="e")

        # --- Footer: Credits & Links ---
        self.frm_credit = ttk.Frame(main)
        self.frm_credit.grid(row=3, column=0, sticky="ew", pady=(gap, 0))
        self.frm_credit_inner = ttk.Frame(self.frm_credit)
        self.frm_credit_inner.pack(anchor="w")

    def _render_credit_line(self) -> None:
        """Render the localized bottom credit line with clickable ``[text](url)`` links."""
        for child in self.frm_credit_inner.winfo_children():
            child.destroy()

        text = self._t("credit_line")
        pos = 0
        for match in _MD_LINK_RE.finditer(text):
            if match.start() > pos:
                ttk.Label(
                    self.frm_credit_inner,
                    text=text[pos : match.start()],
                    style="Credit.TLabel",
                ).pack(side="left")

            label_text, url = match.group(1), match.group(2)
            link_lbl = ttk.Label(
                self.frm_credit_inner,
                text=label_text,
                style="Link.TLabel",
                cursor="hand2",
            )
            link_lbl.bind("<Button-1>", lambda _e, target=url: webbrowser.open(target))
            link_lbl.pack(side="left")
            pos = match.end()

        if pos < len(text):
            ttk.Label(
                self.frm_credit_inner,
                text=text[pos:],
                style="Credit.TLabel",
            ).pack(side="left")

    def _on_info_resize(self, event: tk.Event) -> None:
        """Keep wrapped text flush with the details box across window resizes and DPI scales."""
        wrap = max(self._px(200), event.width - self._px(24))
        for lbl in self._wrap_labels:
            lbl.configure(wraplength=wrap)

    def _schedule_fit_window(self) -> None:
        """Queue a single idle resize so batched text/panel updates only refit once."""
        if self._closed or self._fit_pending:
            return
        self._fit_pending = True
        self.root.after_idle(self._fit_window_to_content)

    def _fit_window_to_content(self) -> None:
        """Resize the window height (and minsize) to fit current localized content cleanly."""
        self._fit_pending = False
        if self._closed:
            return

        self.root.update_idletasks()
        base_w = max(self._px(650), self.root.winfo_reqwidth())
        cur_w = self.root.winfo_width()
        target_w = max(base_w, cur_w) if cur_w > 1 else base_w

        # Sync wraplength to target width first so wrapped label heights settle accurately.
        info_w = self.info_frame.winfo_width()
        wrap_base = info_w if info_w > self._px(200) else (target_w - self._px(36))
        wrap = max(self._px(200), wrap_base - self._px(24))
        for lbl in self._wrap_labels:
            lbl.configure(wraplength=wrap)

        self.root.update_idletasks()
        req_w = max(self._px(650), self.root.winfo_reqwidth())
        req_h = self.root.winfo_reqheight()
        target_w = max(target_w, req_w)

        # Lower minsize before applying geometry so switching to a shorter view can shrink cleanly.
        self.root.minsize(req_w, req_h)
        self.root.geometry(f"{target_w}x{req_h}")

    def _discover_paths(self) -> None:
        """Populate Saved Games and DCS World dropdowns using saved prefs + auto-detection."""
        self._sg_candidates = detect_saved_games_dirs()
        self._dcs_candidates = detect_dcs_install_dirs(self._selected_aircraft_id)

        sg_values = [str(p) for p in self._sg_candidates]
        dcs_values = [str(p) for p in self._dcs_candidates]
        self.cmb_sg.configure(values=sg_values)
        self.cmb_dcs.configure(values=dcs_values)

        if self.prefs.dcs_saved_games_dir and Path(self.prefs.dcs_saved_games_dir).is_dir():
            self.var_sg_dir.set(self.prefs.dcs_saved_games_dir)
        elif sg_values:
            self.var_sg_dir.set(sg_values[0])

        if self.prefs.dcs_install_dir and Path(self.prefs.dcs_install_dir).is_dir():
            self.var_dcs_dir.set(self.prefs.dcs_install_dir)
        elif dcs_values:
            self.var_dcs_dir.set(dcs_values[0])

        sg_raw = self.var_sg_dir.get().strip()
        if sg_raw:
            self.server.refresh_saved_games(Path(sg_raw))

    def _persist_prefs(self) -> None:
        """Save current language, selected aircraft, directories, and VDD options into ``config.ini``."""
        self.prefs = UiPreferences(
            language=self.lang,
            dcs_install_dir=self.var_dcs_dir.get().strip(),
            dcs_saved_games_dir=self.var_sg_dir.get().strip(),
            selected_aircraft=self._selected_aircraft_id,
            use_virtual_display=bool(self.var_use_vdd.get()),
            vdd_auto_toggle=bool(self.var_vdd_auto_off.get()),
            live_feed=bool(self.var_live_feed.get()),
        )
        try:
            save_ui_preferences(self.prefs, self.config_path)
        except OSError as exc:
            logger.warning("Could not save preferences: %s", exc)

    def _toggle_language(self) -> None:
        """Switch UI text live between English and Simplified Chinese."""
        self.lang = "zh" if self.lang == "en" else "en"
        self._configure_styles()
        self._apply_font_updates()
        self._apply_language()
        self._persist_prefs()

    def _apply_font_updates(self) -> None:
        """Refresh fonts on classic ``tk`` widgets after switching language."""
        self.lbl_mode_info.configure(font=self.font_body)
        self.ent_url.configure(font=self.font_mono)

    def _apply_language(self) -> None:
        """Push localized labels to every widget in the window."""
        self.root.title(self._t("app_title"))
        self.lbl_title.configure(text=self._t("app_title"))
        cfg_label = self._cfg_label_name or self._t("config_builtin")
        self.lbl_subtitle.configure(text=self._t("port_note", port=self.settings.http_port, config=cfg_label))
        self.btn_lang.configure(text=self._t("lang_btn"))

        self.frm_server.configure(text=self._t("sec_server"))
        self.lbl_url.configure(text=self._t("lbl_url"))
        self.btn_copy_url.configure(text=self._t("btn_copy"))
        self.btn_open_url.configure(text=self._t("btn_open"))

        self.frm_setup.configure(text=self._t("sec_setup"))
        self.lbl_sg.configure(text=self._t("lbl_saved_games"))
        self.lbl_dcs.configure(text=self._t("lbl_dcs_dir"))
        self.lbl_module.configure(text=self._t("lbl_module"))
        self.btn_browse_sg.configure(text=self._t("btn_browse"))
        self.btn_browse_dcs.configure(text=self._t("btn_browse"))
        self.lbl_detected_title.configure(text=self._t("lbl_detected"))
        self.lbl_choose_mode.configure(text=self._t("lbl_choose_mode"))
        self.rb_none.configure(text=self._t("opt_none"))
        self.rb_display.configure(text=self._t("opt_display"))
        self.rb_patch.configure(text=self._t("opt_patch"))
        self.chk_use_vdd.configure(text=self._t("chk_use_vdd"))
        self.chk_vdd_auto_off.configure(text=self._t("chk_vdd_auto_off"))
        self.chk_live_feed.configure(text=self._t("chk_live_feed"))
        self.btn_apply.configure(text=self._t("btn_apply"))
        self.btn_refresh.configure(text=self._t("btn_refresh"))
        self.rs_add.configure(text=self._t("rs_add"))
        self.rs_remove.configure(text=self._t("rs_remove"))
        self.btn_uninstall.configure(text=self._t("btn_uninstall"))

        self._update_detected_label()
        self._update_mode_info()
        self._update_server_widgets()
        self._render_credit_line()
        self._schedule_fit_window()

    def _update_mode_info(self) -> None:
        """Update the mode description and tint for the selected radio button."""
        mode = self.var_selected_mode.get()
        if mode == "none":
            bg, fg = "#fff7e0", "#4a3800"
            self.info_frame.configure(bg=bg, highlightbackground="#e6c365")
            self.lbl_mode_info.configure(text=self._t("info_none"), bg=bg, fg=fg)
        elif mode == "display_export":
            bg, fg = "#eef5fc", "#1c3654"
            self.info_frame.configure(bg=bg)
            self.lbl_mode_info.configure(text=self._t("info_display"), bg=bg, fg=fg)
        else:
            bg, fg = "#eef8f1", "#1d442a"
            self.info_frame.configure(bg=bg)
            self.lbl_mode_info.configure(text=self._t("info_patch"), bg=bg, fg=fg)
        self._update_vdd_widgets()

    def _on_vdd_pref_changed(self) -> None:
        """Persist Virtual Display checkbox preferences and update widget states."""
        self._persist_prefs()
        self._update_vdd_widgets()

    def _native_capture(self) -> bool:
        """True when the selected aircraft reads cockpit textures via ReShade."""
        meta = get_aircraft(self._selected_aircraft_id).metadata
        return bool(getattr(meta, "native_capture", False))

    def _effective_live_feed(self) -> bool:
        """True when Live Feed is requested and its capture source is usable.

        Aircraft with native (ReShade DX11) capture need neither Display Export
        nor a Virtual Display for the live feed.
        """
        if not bool(self.var_live_feed.get()):
            return False
        if self._native_capture():
            return True
        return (
            self.var_selected_mode.get() == "display_export"
            and bool(self.var_use_vdd.get())
        )

    def _update_vdd_widgets(self) -> None:
        """Refresh Virtual Display panel visibility, status text, and toggle caption."""
        show_vdd = (
            self.var_selected_mode.get() == "display_export"
            or self._native_capture()
            or (self._vdd_status is not None and self._vdd_status.driver_installed)
        )
        live_feed_allowed = (
            not self._busy
            and (
                self._native_capture()
                or (
                    self.var_selected_mode.get() == "display_export"
                    and bool(self.var_use_vdd.get())
                )
            )
        )
        self.chk_live_feed.configure(state="normal" if live_feed_allowed else "disabled")
        self.server.set_live_feed(self._effective_live_feed())

        if show_vdd:
            self.frm_vdd.grid()
        else:
            self.frm_vdd.grid_remove()
            self._schedule_fit_window()
            return

        if self._vdd_status is None:
            self.lbl_vdd_status.configure(text=self._t("vdd_status_missing"), foreground="#555e6b")
            self.btn_vdd_toggle.configure(text=self._t("btn_vdd_on"), state="disabled")
            self.btn_vdd_remove.configure(text=self._t("btn_vdd_remove"), state="disabled")
            self._schedule_fit_window()
            return

        self.btn_vdd_remove.configure(
            text=self._t("btn_vdd_remove"),
            state="disabled" if (self._busy or not self._vdd_status.driver_installed) else "normal",
        )
        if not self._vdd_status.driver_installed:
            self.lbl_vdd_status.configure(text=self._t("vdd_status_missing"), foreground="#555e6b")
            self.btn_vdd_toggle.configure(text=self._t("btn_vdd_on"), state="disabled")
        elif self._vdd_status.monitor_active and self._vdd_status.rect is not None:
            x, y, w, h = self._vdd_status.rect
            self.lbl_vdd_status.configure(
                text=self._t("vdd_status_on", w=w, h=h, x=x, y=y),
                foreground="#1a7f37",
            )
            self.btn_vdd_toggle.configure(
                text=self._t("btn_vdd_off"), state="disabled" if self._busy else "normal"
            )
        else:
            self.lbl_vdd_status.configure(text=self._t("vdd_status_off"), foreground="#9a6700")
            self.btn_vdd_toggle.configure(
                text=self._t("btn_vdd_on"), state="disabled" if self._busy else "normal"
            )
        self._schedule_fit_window()

    def _on_toggle_vdd(self) -> None:
        """Spin the Virtual Display monitor ON or OFF without UAC prompts."""
        if self._busy or self._vdd_status is None or not self._vdd_status.driver_installed:
            return
        sg_raw = self.var_sg_dir.get().strip()
        dcs_raw = self.var_dcs_dir.get().strip()
        sg_path = Path(sg_raw) if sg_raw else None
        dcs_path = Path(dcs_raw) if dcs_raw else None

        if self._vdd_status.monitor_active:
            if is_dcs_running():
                messagebox.showwarning(
                    self._t("dlg_err_title"), self._t("warn_dcs_running_vdd"), parent=self.root
                )
                return

            def _turn_off() -> list[str]:
                lines: list[str] = []
                if disable_vdd_monitor():
                    lines.append("Disabled Virtual Display monitor.")
                if sg_path is not None and sg_path.is_dir():
                    if restore_vdd_graphics_options(sg_path):
                        lines.append("Restored DCS options.lua resolution.")
                return lines

            self._run_background_action(_turn_off, self._t("msg_vdd_off"))
        else:
            def _turn_on() -> list[str]:
                placement = enable_vdd_monitor(strip_height=self.settings.vdd_strip_height)
                lines = [f"Enabled Virtual Display ({placement.width}x{placement.height} at {placement.x},{placement.y})"]
                if sg_path is not None and sg_path.is_dir():
                    total_w = max(placement.primary_width, placement.x + placement.width)
                    total_h = max(placement.primary_height, placement.y + placement.height)
                    apply_vdd_graphics_options(
                        sg_path,
                        total_w,
                        total_h,
                        fallback_w=placement.primary_width,
                        fallback_h=placement.primary_height,
                    )
                    lines.append(f"Updated DCS options.lua -> {total_w}x{total_h} borderless")
                    if is_vdd_display_export_installed(sg_path, aircraft_id=self._selected_aircraft_id):
                        spec = get_aircraft(self._selected_aircraft_id).metadata.display_export
                        vp_w = spec.default_vdd_width if spec is not None else DEFAULT_VDD_VIEWPORT_WIDTH
                        vp_h = spec.default_vdd_height if spec is not None else DEFAULT_VDD_VIEWPORT_HEIGHT
                        mon_path = install_display_export(
                            sg_path,
                            dcs_path,
                            aircraft_id=self._selected_aircraft_id,
                            width=vp_w,
                            height=vp_h,
                            vdd_placement=placement,
                        )
                        lines.append(f"Synced Virtual Display Export ({self._selected_aircraft_id}) -> {mon_path}")
                return lines

            self._run_background_action(
                _turn_on,
                self._t("msg_vdd_on"),
            )

    def _on_remove_vdd(self) -> None:
        """Confirm and cleanly remove all GlassPad virtual monitors and driver files."""
        if self._busy or self._vdd_status is None or not self._vdd_status.driver_installed:
            return
        if is_dcs_running():
            messagebox.showwarning(
                self._t("dlg_err_title"), self._t("warn_dcs_running_vdd"), parent=self.root
            )
            return
        if not messagebox.askyesno(
            self._t("dlg_ok_title"), self._t("confirm_vdd_remove_btn"), parent=self.root
        ):
            return
        sg_raw = self.var_sg_dir.get().strip()
        sg_path = Path(sg_raw) if sg_raw else None

        self.var_use_vdd.set(False)
        self.server.set_live_feed(False)
        self._persist_prefs()

        def _remove() -> list[str]:
            lines: list[str] = []
            if disable_vdd_monitor():
                lines.append("Disabled Virtual Display monitor.")
            lines.extend(uninstall_vdd_driver())
            if sg_path is not None and sg_path.is_dir():
                if restore_vdd_graphics_options(sg_path):
                    lines.append("Restored DCS options.lua resolution.")
                if is_vdd_display_export_installed(sg_path):
                    for p in uninstall_display_export(sg_path):
                        lines.append(f"Removed Virtual Display Export -> {p}")
            return lines

        self._run_background_action(_remove, self._t("msg_vdd_removed"))

    def _update_detected_label(self) -> None:
        """Render the color-coded detected mode badge based on ``self._current_status``."""
        if self._current_status is None:
            self.lbl_detected_val.configure(text="—", foreground="#555e6b")
            return
        mode = self._current_status.active_mode
        color_map = {
            "not_installed": "#6b7280",
            "none": "#9a6700",
            "display_export": "#0969da",
            "game_patch": "#1a7f37",
            "mixed": "#cf222e",
        }
        self.lbl_detected_val.configure(
            text=self._t(f"state_{mode}"),
            foreground=color_map.get(mode, "#1f2933"),
        )

    def refresh_status(self, *, sync_radio: bool = False) -> DcsInstallStatus:
        """Inspect selected DCS directories and update the detected-mode badge.

        Args:
            sync_radio: When True, pre-selects the radio button matching the
                detected active mode.

        Returns:
            Latest ``DcsInstallStatus`` snapshot.
        """
        sg_raw = self.var_sg_dir.get().strip()
        dcs_raw = self.var_dcs_dir.get().strip()
        sg_path = Path(sg_raw) if sg_raw else None
        dcs_path = Path(dcs_raw) if dcs_raw else None

        status = inspect_dcs_status(sg_path, dcs_path, aircraft_id=self._selected_aircraft_id)
        supported = set(get_aircraft(self._selected_aircraft_id).metadata.supported_modes)
        self.rb_none.configure(state="normal" if "none" in supported else "disabled")
        self.rb_display.configure(state="normal" if "display_export" in supported else "disabled")
        self.rb_patch.configure(state="normal" if "game_patch" in supported else "disabled")
        try:
            self._vdd_status = inspect_vdd_status()
        except Exception:
            self._vdd_status = None

        self._current_status = status
        self._update_detected_label()
        self._update_vdd_widgets()

        if sync_radio:
            if status.active_mode in supported:
                self.var_selected_mode.set(status.active_mode)
                if status.active_mode == "display_export" and status.vdd_display_mode:
                    self.var_use_vdd.set(True)
            else:
                self.var_selected_mode.set(next(iter(supported), "none"))
            self._update_mode_info()
        return status

    def _on_module_changed(self) -> None:
        """Update the backend's active aircraft, save prefs, and refresh mode status."""
        chosen_name = self.var_module.get()
        matched_id = next(
            (m.metadata.aircraft_id for m in self._aircraft_list if m.metadata.display_name == chosen_name),
            self._selected_aircraft_id,
        )
        self._selected_aircraft_id = matched_id
        self.server.set_active_aircraft(matched_id)
        self._discover_paths()
        self._persist_prefs()
        self._apply_language()
        self.refresh_status(sync_radio=True)

    def _on_path_changed(self) -> None:
        """Refresh detected mode and persist prefs whenever a directory changes."""
        self._persist_prefs()
        self.refresh_status(sync_radio=False)
        sg_raw = self.var_sg_dir.get().strip()
        if sg_raw:
            self.server.refresh_saved_games(Path(sg_raw))

    def _on_browse_sg(self) -> None:
        """Open a folder picker for the DCS Saved Games directory."""
        chosen = filedialog.askdirectory(
            title=self._t("browse_sg"),
            initialdir=self.var_sg_dir.get() or str(Path.home() / "Saved Games"),
        )
        if chosen:
            self.var_sg_dir.set(chosen)
            self._on_path_changed()

    def _on_browse_dcs(self) -> None:
        """Open a folder picker for the DCS World installation directory."""
        chosen = filedialog.askdirectory(
            title=self._t("browse_dcs"),
            initialdir=self.var_dcs_dir.get() or "C:\\",
        )
        if chosen:
            self.var_dcs_dir.set(chosen)
            self._on_path_changed()

    def _set_busy(self, busy: bool) -> None:
        """Enable or disable setup action buttons while a file operation runs."""
        self._busy = busy
        state = "disabled" if busy else "normal"
        for btn in (
            self.rs_add, self.rs_remove, self.btn_apply, self.btn_refresh,
            self.btn_uninstall, self.btn_browse_sg, self.btn_browse_dcs,
        ):
            btn.configure(state=state)
        if hasattr(self, "btn_vdd_toggle"):
            self._update_vdd_widgets()

    def _run_background_action(self, work_fn, on_done_msg: str) -> None:
        """Execute a filesystem/UAC action off the UI thread so the window stays responsive."""
        self._set_busy(True)

        def _worker() -> None:
            try:
                lines = work_fn()
                self.root.after(
                    0, lambda res=lines: self._finish_background_action(res, on_done_msg, None)
                )
            except Exception as exc:
                logger.exception("Background launcher action failed")
                err_msg = str(exc)
                self.root.after(
                    0, lambda msg=err_msg: self._finish_background_action([], "", msg)
                )

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_background_action(self, lines: list[str], done_msg: str, error: str | None) -> None:
        """Update UI state and logs after a background mode/uninstall action completes."""
        if self._closed:
            return
        self._set_busy(False)
        for ln in lines:
            logger.info("%s", ln)
        self.refresh_status(sync_radio=False)
        sg_raw = self.var_sg_dir.get().strip()
        if sg_raw:
            self.server.refresh_saved_games(Path(sg_raw))
        if error:
            logger.error("%s", error)
            messagebox.showerror(self._t("dlg_err_title"), error, parent=self.root)
        elif done_msg:
            logger.info("%s", done_msg)
            messagebox.showinfo(self._t("dlg_ok_title"), done_msg, parent=self.root)

    def _reshade(self, install: bool) -> None:
        """Ask about the exact file list before handing work to the background thread.

        Args:
            install: True for installation, False for receipt-based removal.
        """
        if self._busy:
            return
        title = self._t("rs_add" if install else "rs_remove")
        try:
            root = Path(self.var_dcs_dir.get().strip())
            folders = capture_folders(root, install)
            binary = None
            if len(folders) > 1:
                choice = messagebox.askyesnocancel(title, self._t("rs_choose"), parent=self.root)
                if choice is None:
                    return
                binary = "bin" if choice else "bin-mt"
            preview, work = prepare_reshade(root, install, binary=binary, lang=self.lang)
        except (ValueError, OSError, RuntimeError) as exc:
            messagebox.showerror(title, str(exc), parent=self.root)
            return
        if messagebox.askyesno(title, self._t("rs_confirm") + "\n\n" + preview, parent=self.root):
            self._run_background_action(work, self._t("rs_done"))

    def _on_apply_mode(self) -> None:
        """Validate paths and apply the selected export/highlight mode."""
        if self._busy:
            return
        mode = self.var_selected_mode.get()
        sg_raw = self.var_sg_dir.get().strip()
        dcs_raw = self.var_dcs_dir.get().strip()
        sg_path = Path(sg_raw) if sg_raw else None
        dcs_path = Path(dcs_raw) if dcs_raw else None

        if sg_path is None or not sg_path.is_dir():
            messagebox.showerror(self._t("dlg_err_title"), self._t("err_no_sg"), parent=self.root)
            return
        if mode == "game_patch":
            status = inspect_dcs_status(sg_path, dcs_path, aircraft_id=self._selected_aircraft_id)
            if not status.dcs_install_valid:
                messagebox.showerror(self._t("dlg_err_title"), self._t("err_no_dcs"), parent=self.root)
                return

        self._persist_prefs()
        use_vdd = mode == "display_export" and bool(self.var_use_vdd.get())
        done_msg = self._t("msg_applied", mode=self._t(f"state_{mode}"))
        self._run_background_action(
            lambda: apply_export_mode(
                mode,
                sg_path,
                dcs_path,
                self.settings,
                aircraft_id=self._selected_aircraft_id,
                use_vdd=use_vdd,
            ),
            done_msg,
        )

    def _on_uninstall_all(self) -> None:
        """Confirm and cleanly remove all installed components without touching other hooks."""
        if self._busy:
            return
        if not messagebox.askyesno(self._t("dlg_ok_title"), self._t("confirm_uninstall"), parent=self.root):
            return
        remove_vdd = False
        if self._vdd_status is not None and self._vdd_status.driver_installed:
            remove_vdd = messagebox.askyesno(
                self._t("dlg_ok_title"), self._t("confirm_remove_vdd"), parent=self.root
            )
        sg_raw = self.var_sg_dir.get().strip()
        dcs_raw = self.var_dcs_dir.get().strip()
        sg_path = Path(sg_raw) if sg_raw else None
        dcs_path = Path(dcs_raw) if dcs_raw else None
        self._run_background_action(
            lambda: uninstall_all(sg_path, dcs_path, remove_vdd_driver=remove_vdd),
            self._t("msg_uninstalled"),
        )

    def start_server(self) -> None:
        """Start the background FastAPI/Uvicorn server and refresh header widgets."""
        self.server.start()
        logger.info("Starting server on %s ...", self.var_lan_url.get())
        self._update_server_widgets()

    def stop_server(self) -> None:
        """Stop the background FastAPI/Uvicorn server and refresh header widgets."""
        self.server.stop()
        logger.info("Server stopped.")
        self._update_server_widgets()

    def _on_toggle_server(self) -> None:
        """Toggle server running state from the Start/Stop button."""
        if self.server.is_running:
            self.stop_server()
        else:
            self.start_server()

    def _on_copy_url(self) -> None:
        """Copy the browser LAN URL to the Windows clipboard with brief button feedback."""
        self.root.clipboard_clear()
        self.root.clipboard_append(self.var_lan_url.get())
        self.btn_copy_url.configure(text=self._t("btn_copied"))
        if self._copied_after_id is not None:
            self.root.after_cancel(self._copied_after_id)
        self._copied_after_id = self.root.after(
            1400, lambda: self.btn_copy_url.configure(text=self._t("btn_copy"))
        )

    def _on_open_url(self) -> None:
        """Open the local DCS GlassPad page in the default browser."""
        webbrowser.open(f"http://127.0.0.1:{self.settings.http_port}")

    def _update_server_widgets(self) -> None:
        """Refresh server status dot, button caption, and live DCS link summary."""
        running = self.server.is_running
        color = "#1a7f37" if running else "#8c959f"
        self.dot_server.itemconfigure(self._dot_id, fill=color)
        self.lbl_server_status.configure(
            text=self._t("status_running") if running else self._t("status_stopped")
        )
        self.btn_toggle_server.configure(
            text=self._t("btn_stop") if running else self._t("btn_start")
        )

        bridge = self.server.bridge if running else None
        if bridge is not None and bridge.connected:
            active_backend = bridge.get_backend(self._selected_aircraft_id)
            export_mode = active_backend.export_mode
            if export_mode == "patched":
                mode_tag = self._t("mode_tag_patched")
            elif export_mode == "display_export":
                mode_tag = self._t("mode_tag_display_export")
            else:
                mode_tag = self._t("mode_tag_vanilla")
            ac = bridge.dcs_aircraft_name or get_aircraft(self._selected_aircraft_id).metadata.display_name
            self.lbl_dcs_link.configure(
                text=self._t("dcs_connected", aircraft=ac, mode=mode_tag),
                foreground="#1a7f37",
            )
        else:
            self.lbl_dcs_link.configure(text=self._t("dcs_waiting"), foreground="#555e6b")

    def _poll_server_status(self) -> None:
        """Refresh running server and live DCS link indicators periodically."""
        if self._closed:
            return
        self._update_server_widgets()
        self.root.after(500, self._poll_server_status)

    def _on_close(self) -> None:
        """Stop the server, optionally turn off the Virtual Display, and close the window."""
        self._closed = True
        try:
            if bool(self.var_vdd_auto_off.get()):
                if is_dcs_running():
                    logger.info("Keeping Virtual Display active on exit because DCS is still running.")
                else:
                    st = inspect_vdd_status()
                    if st.monitor_active:
                        disable_vdd_monitor()
                        sg_raw = self.var_sg_dir.get().strip()
                        if sg_raw:
                            sg_path = Path(sg_raw)
                            restore_vdd_graphics_options(sg_path)
        except Exception as exc:
            logger.warning("Cleanup of Virtual Display on exit failed: %s", exc)
        self.server.stop(timeout=3.0)
        self.root.destroy()


def _set_windows_app_id(app_id: str = "DCSGlassPad.Launcher.1") -> None:
    """Assign a dedicated Windows AppUserModelID so the taskbar uses our custom icon."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def launch_gui(
    config_path: Path | None = None,
    *,
    aircraft_id: str | None = None,
    auto_start: bool = True,
) -> None:
    """Enable high-DPI mode, create the Tk window, and run the launcher main loop.

    Args:
        config_path: Optional explicit ``config.ini`` path.
        aircraft_id: Optional aircraft ID overriding ``config.ini`` at startup.
        auto_start: When True, automatically starts the FastAPI server on open.
    """
    enable_high_dpi()
    _set_windows_app_id()
    root = tk.Tk()
    GlassPadLauncherApp(root, config_path=config_path, aircraft_id=aircraft_id, auto_start=auto_start)
    root.mainloop()
