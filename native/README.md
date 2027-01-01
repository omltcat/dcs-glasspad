# Native DX11 capture

This directory contains the C++ source for `GlassPad.addon64`. ReShade loads the compiled add-on inside the game. It tracks render targets and copies the requested instrument images into shared memory for GlassPad. The ReShade runtime is supplied separately.

**Adding an aircraft?** Start with the [ReShade developer guide](../docs/RESHADE.md). It covers the capture pipeline, catalog inspection, target selection, a two-display example and per-channel stream integration. Keep aircraft-specific matching in `aircraft/<id>/`.

## Source map

| Task | Entry point |
| --- | --- |
| Compile the x64 add-on | [build.cmd](reshade/build.cmd) |
| Track DX11 views and publish independent slots | [capture.cpp](reshade/capture.cpp) |
| Read the catalog, request targets and decode pixels | [Reader and CaptureService](../backend/reshade.py) |
| Inspect the existing viewport stream | [ViewportStreamer](../backend/viewport_stream.py) |
| Preview installation or removal | [DCS manager](../backend/dcs_manager.py) |
| Check file ownership and handle rollback | [ReShade manager](../backend/reshade_manager.py) |
| Test installation in temporary directories | [Installer tests](reshade/test_install.py) |

## Changing the shared memory layout

The v5 producer owns the catalog and eight independently published BGRA8 slots. The reader owns the heartbeat and each slot’s requested view, bind occurrence and generation. An odd sequence or generation marks a write in progress. A frame is usable only when its slot matches the requested generation. See the [reader tests](reshade/test_reader.py) for layout and isolation checks.

For an incompatible change, update the C++ header and layout assertions, Python offsets and structure formats, mapping name and protocol version together. Test that a mismatched reader fails before it decodes any pixels.
