"""Own only the files introduced by GlassPad. Never launch or modify DCS binaries."""

import configparser
import hashlib
import json
import os
from pathlib import Path

from backend.i18n import capture_text as tr
from backend.vdd_manager import is_dcs_running

PAYLOAD = Path(__file__).resolve().parents[1] / "assets" / "reshade"
MARK = "GlassPad.install.json"
ADD = "GlassPad.addon64"
DLL = "dxgi.dll"
INI = "ReShade.ini"
DEFAULT = b"[GENERAL]\r\nNoReloadOnInit=1\r\nNoEffectCache=1\r\n\r\n[OVERLAY]\r\nTutorialProgress=4\r\nShowFPS=0\r\nShowClock=0\r\nShowFrameTime=0\r\nShowPresetName=0\r\nShowPresetTransitionMessage=0\r\nShowScreenshotMessage=0\r\n"
# The add-on varies by toolchain. Store its actual digest in the receipt.
# The runtime and default INI have fixed digests independent of the build.
HASH = {
    DLL: "df86e94e6ed75c8cc19866a33064ca6467e6122f8bcdb595f8d234241540852b",
    ADD: None,
    INI: hashlib.sha256(DEFAULT).hexdigest(),
}


def digest(path):
    """Read the current file contents before trusting an ownership claim.

    Args:
        path: Local file to check.

    Returns:
        Lowercase SHA-256 hex digest.

    Raises:
        OSError: The file cannot be read.
    """
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def create(path, data):
    """Create one new file exclusively and flush it before verification.

    Args:
        path: Destination that must not already exist.
        data: Complete file contents.

    Raises:
        FileExistsError: Another installer or user already owns the path.
        OSError: Writing failed. A partial new file is removed if possible.
    """
    with path.open("xb") as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            path.unlink(missing_ok=True)
            raise


def check_root(folder, lang="en"):
    """Check the installation boundary again before any managed change.

    Args:
        lang: Launcher language code.
        folder: Absolute local bin or bin-mt path containing DCS.exe.

    Raises:
        ValueError: The folder is invalid or redirected.
        RuntimeError: DCS is running.
    """
    if (
        not folder.is_absolute()
        or folder.name.lower() not in ("bin", "bin-mt")
        or folder.resolve() != folder
        or str(folder).startswith("\\\\")
        or not (folder / "DCS.exe").is_file()
    ):
        raise ValueError(tr(lang, "rs_root"))
    if is_dcs_running():
        raise RuntimeError(tr(lang, "rs_running"))


def addon_dir(folder, lang="en"):
    """Honor a local ReShade add-on directory without editing user settings.

    Args:
        lang: Launcher language code.
        folder: Validated directory containing the graphics runtime.

    Returns:
        Existing add-on directory, defaulting to the runtime directory.

    Raises:
        ValueError: The INI cannot be trusted or the path leaves the install tree.
    """
    path = folder / INI
    if not path.exists():
        return folder
    if path.resolve() != path or path.stat().st_size > 4 * 1024**2:
        raise ValueError(tr(lang, "rs_ini_path"))
    cfg = configparser.ConfigParser(
        interpolation=None, strict=False, allow_no_value=True
    )
    try:
        cfg.read_string(path.read_text("utf-8-sig"))
    except (UnicodeError, configparser.Error) as e:
        raise ValueError(tr(lang, "rs_ini_parse")) from e
    rel = (cfg.get("ADDON", "AddonPath", fallback="") or "").strip().strip('"')
    dest = Path(os.path.abspath(folder / rel))
    if not dest.is_relative_to(folder) or dest.resolve() != dest or not dest.is_dir():
        raise ValueError(tr(lang, "rs_addon_dir"))
    return dest


def runtime_version(path):
    """Read version resources without loading an existing DLL as code.

    Args:
        path: Existing local graphics wrapper.

    Returns:
        ReShade x64 product version for the compatibility prompt or None.
        Metadata identifies a candidate only. It cannot prove add-on support.
    """
    if os.name != "nt":
        return None
    import ctypes as ct

    with path.open("rb") as stream:
        if stream.read(2) != b"MZ":
            return None
        stream.seek(60)
        stream.seek(int.from_bytes(stream.read(4), "little"))
        if stream.read(6) != b"PE\0\0\x64\x86":
            return None
    api = ct.WinDLL("version")
    size = api.GetFileVersionInfoSizeW(str(path), None)
    if not 0 < size <= 1024 * 1024:
        return None
    buf = ct.create_string_buffer(size)
    if not api.GetFileVersionInfoW(str(path), 0, size, buf):
        return None

    def query(key):
        """Return the address of a field within the version resource."""
        ptr, length = ct.c_void_p(), ct.c_uint()
        if (
            api.VerQueryValueW(buf, key, ct.byref(ptr), ct.byref(length))
            and length.value
        ):
            return ptr.value
        return None

    translation = query(r"\VarFileInfo\Translation")
    if not translation:
        return None
    lang, code = (ct.c_ushort * 2).from_address(translation)
    prefix = f"\\StringFileInfo\\{lang:04x}{code:04x}\\"
    fields = [
        query(prefix + key)
        for key in ("ProductName", "OriginalFilename", "ProductVersion")
    ]
    if all(fields):
        name, filename, version = map(ct.wstring_at, fields)
        if name == "ReShade" and filename.lower() == "reshade64.dll":
            return version
    return None


def plan(folder, lang="en", *, reuse_digest=None):
    """Resolve a non-destructive installation plan without writing files.

    Args:
        lang: Launcher language code.
        folder: Validated game binary directory.
        reuse_digest: Existing runtime hash bound to the preview.

    Returns:
        New paths in write order. A new runtime goes last so its add-on and
        configuration are present before the host can load it.

    Raises:
        ValueError: Existing graphics components are ambiguous or incompatible.
    """
    if (folder / MARK).exists():
        raise ValueError(tr(lang, "rs_installed"))
    hosts = [f for f in (folder / DLL, folder / "d3d11.dll") if f.exists()]
    if len(hosts) > 1 or any(f.resolve() != f for f in hosts):
        raise ValueError(tr(lang, "rs_host"))
    if hosts:
        current = digest(hosts[0])
        if reuse_digest is not None and current != reuse_digest:
            raise ValueError(tr(lang, "rs_plan"))
        if current != HASH[DLL] and (
            current != reuse_digest or not runtime_version(hosts[0])
        ):
            raise ValueError(tr(lang, "rs_host"))
    if not hosts and any(
        (folder / name).exists()
        for name in ("ReShade64.dll", "ReShade32.dll", "d3d9.dll", "opengl32.dll")
    ):
        raise ValueError(tr(lang, "rs_wrapper"))
    dest = addon_dir(folder, lang=lang)
    if any(
        (d / name).exists()
        for d in {dest, folder}
        for name in (ADD, "Volfrax23.addon64")
    ):
        raise ValueError(tr(lang, "rs_duplicate"))
    if not hosts and any(
        f.suffix.lower() in (".addon", ".addon64") for f in dest.iterdir()
    ):
        raise ValueError(tr(lang, "rs_orphan"))
    files = [dest / ADD]
    if not hosts:
        if not (folder / INI).exists():
            files.append(folder / INI)
        files.append(folder / DLL)
    return files


def record(folder, lang="en"):
    """Validate the receipt as untrusted input before planning removal.

    Args:
        lang: Launcher language code.
        folder: Validated game binary directory.

    Returns:
        Ordered paths and the digest of the locally built add-on. Only known
        file names and layouts produced by the installer are accepted.

    Raises:
        ValueError: The receipt is missing, malformed or refers to unexpected files.
    """
    mark = folder / MARK
    if not mark.is_file() or mark.resolve() != mark or mark.stat().st_size > 8192:
        raise ValueError(tr(lang, "rs_receipt"))
    try:
        data = json.loads(mark.read_text("utf8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(tr(lang, "rs_receipt")) from exc
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError(tr(lang, "rs_ownership"))
    files = data.get("files")
    if not isinstance(files, list) or not 1 <= len(files) <= 3:
        raise ValueError(tr(lang, "rs_list"))
    result = []
    for name in files:
        if not isinstance(name, str) or ".." in Path(name).parts or Path(name).anchor:
            raise ValueError(tr(lang, "rs_path"))
        path = folder / name
        if (
            Path(name).is_absolute()
            or not path.is_relative_to(folder)
            or path.resolve() != path
            or path.name not in HASH
            or (path.name != ADD and path.parent != folder)
            or (
                path.name == ADD
                and path.parent != folder
                and path.parent != addon_dir(folder, lang=lang)
            )
        ):
            raise ValueError(tr(lang, "rs_moved"))
        result.append(path)
    if [x.name for x in result] not in ([ADD], [ADD, DLL], [ADD, INI, DLL]):
        raise ValueError(tr(lang, "rs_original"))
    addon_hash = data.get("addon_sha256")
    if not isinstance(addon_hash, str) or len(addon_hash) != 64:
        raise ValueError(tr(lang, "rs_digest"))
    return result, addon_hash


def shared_reason(folder, paths, lang="en"):
    """Check whether removing the runtime could affect other content.

    Args:
        lang: Launcher language code.
        folder: Game binary directory.
        paths: Files listed in a validated receipt.

    Returns:
        An explanation when the runtime must stay, or an empty string if private.
        Changed settings may reference files outside the local directory.

    Raises:
        OSError: The caller must retain the runtime if inventory fails.
    """
    if folder / DLL not in paths:
        return tr(lang, "rs_existing")
    if folder / INI not in paths:
        return tr(lang, "rs_settings")
    for file in (folder / INI, folder / DLL):
        if not file.is_file() or digest(file) != HASH[file.name]:
            return tr(lang, "rs_changed", name=file.name)
    # Bound traversal and never follow junctions into unrelated directories.
    pending = [folder]
    budget = 4096
    while pending:
        for item in pending.pop().iterdir():
            budget -= 1
            if (
                budget < 0
                or item.is_symlink()
                or getattr(item, "is_junction", lambda: False)()
            ):
                return tr(lang, "rs_exclusive")
            if item in paths:
                continue
            name = item.name.lower()
            if item.is_dir():
                if name.startswith("reshade") or name in (
                    "shaders",
                    "presets",
                    "addons",
                ):
                    return tr(lang, "rs_extra")
                pending.append(item)
            elif item.suffix.lower() in (
                ".addon",
                ".addon64",
                ".addon32",
                ".fx",
                ".fxh",
                ".ini",
            ) or name in ("d3d11.dll", "reshade64.dll", "reshade32.dll"):
                return tr(lang, "rs_foreign", name=item.name)
    return ""


def removal_plan(folder, addon_only=False, lang="en"):
    """Restrict deletion to verified files and preserve shared installations.

    Args:
        lang: Launcher language code.
        folder: Game binary directory.
        addon_only: Always retain the graphics runtime and its configuration.

    Returns:
        Paths to remove, retention reason and expected add-on digest.

    Raises:
        ValueError: The receipt is invalid or the add-on has been replaced.
    """
    paths, addon_hash = record(folder, lang=lang)
    addon = paths[0]
    if addon.exists() and (not addon.is_file() or digest(addon) != addon_hash):
        raise ValueError(tr(lang, "rs_replaced"))
    try:
        reason = shared_reason(folder, paths, lang=lang)
    except OSError:
        reason = tr(lang, "rs_inventory")
    if addon_only and not reason:
        reason = tr(lang, "rs_only")
    return ([addon] if reason else paths), reason, addon_hash


def manage(folder, action, expected=None, lang="en", *, reuse_digest=None):
    """Apply the confirmed operation, rechecking ownership on the worker thread.

    Args:
        lang: Launcher language code.
        folder: Game binary directory chosen through dcs_manager.
        action: install, remove or remove-addon.
        expected: Optional ordered paths from the confirmation dialog.
        reuse_digest: Hash of a recognized host approved in the preview.

    Returns:
        Log messages explaining any retained runtime.

    Raises:
        ValueError: A conflict, changed plan or hash mismatch prevented completion.
        RuntimeError: DCS started before the operation.
        OSError: A file could not be read or written. Installation attempts to
            roll back only the files successfully created by this invocation.
    """
    if action not in ("install", "remove", "remove-addon"):
        raise ValueError(tr(lang, "rs_action"))
    check_root(folder, lang=lang)
    mark = folder / MARK
    if action != "install":
        paths, reason, addon_hash = removal_plan(
            folder, action == "remove-addon", lang=lang
        )
        if expected is not None and paths != expected:
            raise ValueError(tr(lang, "rs_removal"))
        for path in paths:
            if path.exists():
                if path.resolve() != path or digest(path) != (
                    addon_hash if path.name == ADD else HASH[path.name]
                ):
                    raise ValueError(tr(lang, "rs_modified"))
                path.unlink()
        mark.unlink()
        return [tr(lang, "rs_retained", reason=reason)] if reason else []
    paths = plan(folder, lang=lang, reuse_digest=reuse_digest)
    if expected is not None and paths != expected:
        raise ValueError(tr(lang, "rs_plan"))
    if any(not (PAYLOAD / path.name).is_file() for path in paths if path.name != INI):
        raise ValueError(tr(lang, "rs_payload"))
    blobs = {
        f.name: DEFAULT if f.name == INI else (PAYLOAD / f.name).read_bytes()
        for f in paths
    }
    addon_hash = hashlib.sha256(blobs[ADD]).hexdigest()
    if not blobs[ADD] or any(
        name != ADD and hashlib.sha256(data).hexdigest() != HASH[name]
        for name, data in blobs.items()
    ):
        raise ValueError(tr(lang, "rs_verify"))
    receipt = json.dumps(
        {
            "version": 1,
            "addon_sha256": addon_hash,
            "files": [str(x.relative_to(folder)) for x in paths],
        }
    ).encode()
    # Claim the receipt exclusively so concurrent installs fail before writing.
    create(mark, receipt)
    done = []
    try:
        for path in paths:
            create(path, blobs[path.name])
            done.append(path)
            if digest(path) != (addon_hash if path.name == ADD else HASH[path.name]):
                raise ValueError(tr(lang, "rs_write"))
    except BaseException:
        # Preserve any file another writer replaced during the failed job.
        for path in reversed(done):
            if digest(path) == (addon_hash if path.name == ADD else HASH[path.name]):
                path.unlink()
        mark.unlink()
        raise
    return []
