"""Per-channel routing tests without a running DCS process or desktop capture."""

import asyncio
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

if sys.platform != "win32":
    raise unittest.SkipTest("Windows capture adapter")

from backend.aircraft_base import ReShadeChannel
from backend.config import RuntimeSettings
from backend.viewport_stream import ViewportStreamer


class Viewer:
    """Collect the public stream events in delivery order."""

    def __init__(self):
        self.events = []

    async def send_bytes(self, data):
        self.events.append(data)

    async def send_json(self, data):
        self.events.append(data["available"])


class Channels(unittest.IsolatedAsyncioTestCase):
    async def test_mixed(self):
        """Two direct viewers share a slot. Losing it leaves the screen live."""
        binding = ReShadeChannel(lambda _: [], bool, stale_ms=None)
        meta = SimpleNamespace(
            channels=("one", "two"), default_channel="one", reshade={"one": binding}
        )
        stream = ViewportStreamer(
            RuntimeSettings(display_export_live_feed_fps=60),
            modules={"test": SimpleNamespace(metadata=meta)},
            enabled=True,
            capturer=Mock(),
        )
        sub = Mock()
        image = SimpleNamespace(bgra=b"raw", png=lambda: b"direct")
        sub.latest.return_value = ("ready", image)
        stream._subscribe = Mock(return_value=sub)
        screen = ("test", "two")
        stream._capture_targets_once = Mock(
            return_value=("streaming", "", {screen: b"screen"})
        )
        a, b, c = Viewer(), Viewer(), Viewer()

        async def until(predicate):
            for _ in range(100):
                if predicate():
                    return
                await asyncio.sleep(0.01)
            self.fail("Stream did not reach the expected state")

        await stream.add_client(a, "test")
        await stream.add_client(b, "test", "two")
        stream.start()
        try:
            await until(lambda: b"direct" in a.events and b"screen" in b.events)
            await stream.add_client(c, "test")
            self.assertEqual(c.events, [True, b"direct"])
            self.assertEqual(stream.capture_snapshot_png("test", "one"), b"direct")
            stream._subscribe.assert_called_once_with(binding)
            sub.latest.return_value = ("stale", None)
            await until(lambda: a.events[-1] is False)
            self.assertNotIn(False, b.events[1:])
            self.assertNotIn(b"direct", b.events)
            self.assertIsNone(stream.capture_snapshot_png("test", "one"))
            sub.latest.return_value = ("ready", image)
            await until(lambda: a.events.count(b"direct") == 2)
            await stream.set_client_channel(a, "two")
            self.assertEqual(a.events[-1], b"screen")
            stream.remove_client(c)
            await until(lambda: sub.close.called)
            for call in stream._capture_targets_once.call_args_list:
                self.assertEqual(call.args[0], {screen})
        finally:
            await stream.stop()
        sub.close.assert_called_once()
