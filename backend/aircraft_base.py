"""Abstract base classes and declarative specs for DCS GlassPad aircraft modules.

The core server, UDP bridge, MonitorSetup manager, and launcher GUI interact
exclusively through these contracts so aircraft-specific code and data stay
self-contained inside ``aircraft/<id>/`` and never touch external DCS files
directly.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from backend.config import RuntimeSettings
    from backend.vdd_manager import VddPlacement

# Signature for sending a raw performClickableAction packet to DCS:
# (device_id, cmd_id, value, count=1) -> True if dispatched.
SendDcsCommandFn = Callable[[int, int, float, int], bool]


@dataclass(frozen=True)
class ViewportDef:
    """Declares one exported DCS cockpit viewport owned by an aircraft module.

    Attributes:
        lua_name: Global Lua viewport variable name written into MonitorSetup
            (e.g. ``"C130J_PILOT_CNI"``).
        channel: Logical seat or display channel key used by the streamer and
            pixel probe (e.g. ``"pilot"`` or ``"copilot"``).
        overlay_width: Optional per-viewport width override in corner-overlay mode.
        overlay_height: Optional per-viewport height override in corner-overlay mode.
        vdd_width: Optional per-viewport width override in Virtual Display mode.
        vdd_height: Optional per-viewport height override in Virtual Display mode.
    """

    lua_name: str
    channel: str
    overlay_width: int | None = None
    overlay_height: int | None = None
    vdd_width: int | None = None
    vdd_height: int | None = None


@dataclass(frozen=True)
class DisplayLayoutContext:
    """Layout parameters supplied by ``dcs_manager`` when rendering a module's viewports.

    Attributes:
        vdd_placement: Active Virtual Display geometry, or ``None`` for corner-overlay mode.
        overlay_width: Default pixel width per viewport in overlay mode.
        overlay_height: Default pixel height per viewport in overlay mode.
        vdd_width: Default pixel width per viewport in Virtual Display mode.
        vdd_height: Default pixel height per viewport in Virtual Display mode.
    """

    vdd_placement: VddPlacement | None
    overlay_width: int
    overlay_height: int
    vdd_width: int
    vdd_height: int


@dataclass(frozen=True)
class DisplayExportSpec:
    """Declarative specification for an aircraft's MonitorSetup viewport exports.

    The core ``dcs_manager`` owns reading and writing DCS's MonitorSetup file
    and wraps each aircraft's generated Lua inside clearly delimited module
    markers so multiple aircraft coexist without stepping on one another.

    Attributes:
        viewports: Ordered tuple of viewports to export into MonitorSetup.
        default_overlay_width: Default width per viewport in corner-overlay mode.
        default_overlay_height: Default height per viewport in corner-overlay mode.
        default_vdd_width: Default width per viewport in Virtual Display mode.
        default_vdd_height: Default height per viewport in Virtual Display mode.
        tone_lift_lut: Optional 256-byte lookup table applied when streaming PNG
            frames to brighten dim cockpit exports.
        render_lua: Optional callback returning Lua statement lines for the
            module's MonitorSetup block. When ``None``, ``dcs_manager`` lays out
            ``viewports`` side by side automatically.
    """

    viewports: tuple[ViewportDef, ...]
    default_overlay_width: int = 120
    default_overlay_height: int = 80
    default_vdd_width: int = 720
    default_vdd_height: int = 512
    tone_lift_lut: bytes | None = None
    render_lua: Callable[[DisplayLayoutContext], list[str]] | None = None

    @property
    def viewport_keys(self) -> dict[str, str]:
        """Return a mapping of ``{lua_viewport_name: channel}`` for parsing."""
        return {vp.lua_name: vp.channel for vp in self.viewports}


@dataclass(frozen=True)
class GamePatchSpec:
    """Declarative specification for an optional, reversible DCS game-file patch.

    The core ``dcs_manager`` handles file reads, exact byte round-tripping,
    and Windows UAC elevation so aircraft modules never modify DCS install
    files themselves.

    Attributes:
        relative_path: Target file path relative to the DCS World install root.
        start_marker: Unique marker placed at the start of the injected block.
        end_marker: Unique marker placed at the end of the injected block.
        no_eof_nl_tag: Tag inserted when the original file lacked a trailing newline.
        lua_block: Verbatim Lua block inserted between the markers (must include
            ``start_marker`` and ``end_marker``).
        validate_target: Callback validating original file content; raises
            ``ValueError`` if the target file does not match expectations.
    """

    relative_path: Path
    start_marker: str
    end_marker: str
    no_eof_nl_tag: str
    lua_block: str
    validate_target: Callable[[str], None]


@dataclass(frozen=True)
class AircraftMetadata:
    """Static metadata describing a registered DCS GlassPad aircraft module.

    Attributes:
        aircraft_id: Canonical lowercase package/CLI identifier (e.g. ``"c130j"``).
        display_name: Human-readable name shown in the launcher GUI and API.
        channels: Supported logical seat or display channels.
        default_channel: Default channel selected for new WebSocket clients.
        supported_modes: Supported highlight/export modes (subset of
            ``("none", "display_export", "game_patch")``).
        frontend_dir: Absolute path to the aircraft's static frontend folder.
        frontend_entry: Entry HTML filename inside ``frontend_dir``.
        data_dir: Absolute path to the aircraft's bundled data folder.
        lua_dir: Absolute path to the aircraft's DCS Lua export script folder.
        dcs_install_marker: Optional relative path inside a DCS install root
            confirming this aircraft module is installed.
        display_export: Optional MonitorSetup viewport export specification.
        game_patch: Optional reversible DCS game-file patch specification.
        native_capture: True when the module reads cockpit textures directly
            through the shared ReShade DX11 capture service instead of (or in
            addition to) MonitorSetup viewports or window capture.
        mode_info: Optional per-language localized copy overriding generic GUI
            strings (e.g. ``{"en": {"info_patch": "..."}, "zh": {...}}``).
    """

    aircraft_id: str
    display_name: str
    channels: tuple[str, ...]
    default_channel: str
    supported_modes: tuple[str, ...]
    frontend_dir: Path
    data_dir: Path
    lua_dir: Path
    frontend_entry: str = "index.html"
    dcs_install_marker: Path | None = None
    display_export: DisplayExportSpec | None = None
    game_patch: GamePatchSpec | None = None
    native_capture: bool = False
    mode_info: dict[str, dict[str, str]] = field(default_factory=dict)


class AircraftBackend(ABC):
    """Per-aircraft runtime handler owned by ``DcsUdpBridge``."""

    def start(self) -> None:
        """Start any background tasks needed by this aircraft backend."""

    async def stop(self) -> None:
        """Stop background tasks cleanly during server shutdown."""

    @abstractmethod
    def subscribe(self, callback: Callable[[str, dict[str, Any]], Any]) -> None:
        """Register a callback invoked with ``(channel, state_dict)`` on updates.

        Args:
            callback: Listener receiving the updated channel name and JSON state.
        """

    @abstractmethod
    def unsubscribe(self, callback: Callable[[str, dict[str, Any]], Any]) -> None:
        """Unregister a previously attached state update callback.

        Args:
            callback: Listener to remove.
        """

    @property
    @abstractmethod
    def export_mode(self) -> str:
        """Return the active export mode label reported for this aircraft."""

    @abstractmethod
    def handle_dcs_packet(
        self,
        payload: dict[str, Any],
        *,
        connected: bool,
        dcs_aircraft: str,
    ) -> None:
        """Process one decoded JSON datagram routed from DCS World.

        Args:
            payload: Decoded JSON telemetry dictionary from Lua.
            connected: Current overall DCS UDP link status.
            dcs_aircraft: Raw ``LoGetSelfData().Name`` string from DCS.
        """

    @abstractmethod
    def get_channel_state(
        self,
        channel: str,
        *,
        connected: bool,
        dcs_aircraft: str,
    ) -> dict[str, Any]:
        """Return the latest JSON-serializable state snapshot for ``channel``.

        Args:
            channel: Seat or display channel identifier.
            connected: Current overall DCS UDP link status.
            dcs_aircraft: Raw ``LoGetSelfData().Name`` string from DCS.

        Returns:
            Dictionary ready to transmit over WebSocket.
        """

    @abstractmethod
    async def handle_ws_message(
        self,
        channel: str,
        msg: dict[str, Any],
    ) -> tuple[str, dict[str, Any] | None]:
        """Handle one JSON message sent by a connected browser WebSocket client.

        Args:
            channel: Current channel bound to this WebSocket connection.
            msg: Decoded JSON command object from the browser.

        Returns:
            Tuple ``(updated_channel, optional_direct_state)``. Returning a
            non-``None`` state dict asks the server to send it directly to the
            calling client (e.g. immediately after switching seats).
        """

    @abstractmethod
    def refresh_saved_games(self, saved_games_dir: Path | None) -> None:
        """Notify the backend that the DCS Saved Games folder or mode changed.

        Args:
            saved_games_dir: Updated ``Saved Games/DCS`` directory, or ``None``.
        """

    @abstractmethod
    def get_health_info(self) -> dict[str, Any]:
        """Return aircraft-specific diagnostics merged into ``/api/health``.

        Returns:
            JSON-serializable dictionary of diagnostic fields.
        """


class AircraftModule(ABC):
    """Plugin entry point returned by ``aircraft.<id>.get_module()``."""

    @property
    @abstractmethod
    def metadata(self) -> AircraftMetadata:
        """Return static metadata describing this aircraft module."""

    @abstractmethod
    def matches_dcs_aircraft(self, aircraft_name: str) -> bool:
        """Return True when a DCS ``LoGetSelfData().Name`` belongs to this module.

        Args:
            aircraft_name: Aircraft name reported by DCS World.

        Returns:
            True if this module should handle telemetry for ``aircraft_name``.
        """

    @abstractmethod
    def create_backend(
        self,
        settings: RuntimeSettings,
        send_cmd: SendDcsCommandFn,
    ) -> AircraftBackend:
        """Instantiate the runtime backend handler for this aircraft.

        Args:
            settings: Active server/UDP/display-export runtime settings.
            send_cmd: Callback sending raw clickable-action commands to DCS.

        Returns:
            Initialized ``AircraftBackend`` instance.
        """

    def open_display(self, channel: str) -> Any | None:
        """Open the native (ReShade DX11) capture source for ``channel`` if any.

        Modules without native capture keep the default ``None`` and are served
        by the viewport/window path in ``backend.viewport_stream``.  A returned
        provider must expose ``latest() -> (status, Image | None)`` and
        ``close()``; the viewport streamer closes it when the stream stops.

        Args:
            channel: One of the channel keys declared in ``metadata.channels``.

        Returns:
            Provider instance, or ``None`` when screen capture should be used.
        """
        return None

    def close_display(self, channel: str) -> None:
        """Close a provider previously returned by :meth:`open_display`."""
        return None
