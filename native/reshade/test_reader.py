"""ABI and slot isolation tests with a local memory buffer. No game required."""

import ctypes as ct
import sys
import unittest
from unittest.mock import patch

if sys.platform != "win32":
    raise unittest.SkipTest("Windows shared memory reader")

from backend.reshade import (
    BASE,
    CATALOG,
    CHANNELS,
    ENTRY,
    HEADER,
    MAGIC,
    SLOT,
    STRIDE,
    CaptureService,
    Reader,
    Target,
    Unavailable,
    ticks,
)


class SlotProtocol(unittest.TestCase):
    """Exercise the actual reader against a producer with two independent slots."""

    def setUp(self):
        self.buffer = ct.create_string_buffer(BASE + STRIDE + 128 * 32 * 4)
        HEADER.pack_into(self.buffer, 0, MAGIC, 5, 0, 0, 1, 1, 0, 0)
        ENTRY.pack_into(self.buffer, CATALOG, 7, 128, 32, 28, 0, 4, 2, 5, 3, 0, 0, b"")
        self.reader = Reader.__new__(Reader)
        self.reader.base = ct.addressof(self.buffer)
        self.reader.requests = [None] * CHANNELS
        self.reader.last = [None] * CHANNELS

    def publish(self, i, target, stamp, status=1):
        """Emulate a completed write with the current slot generation."""
        gen = self.reader.requests[i][0]
        SLOT.pack_into(
            self.buffer,
            HEADER.size + SLOT.size * i,
            gen,
            *target,
            2,
            gen,
            target.id,
            128,
            32,
            status,
            stamp,
            1,
            0,
        )

    @patch("backend.reshade.ticks", return_value=1000)
    def test_rectangle_and_order(self, clock):
        (row,) = self.reader.catalog()
        self.assertEqual(
            (row.width, row.height, row.first_bind, row.last_bind, row.binds),
            (128, 32, 2, 5, 3),
        )
        self.reader.poll(0, Target(7, 1))
        self.publish(0, Target(7, 1), clock())
        status, image = self.reader.poll(0, Target(7, 1))
        self.assertEqual(status, "ready")
        self.assertEqual(len(image.bgra), 128 * 32 * 4)
        self.assertEqual(image.png()[16:24], b"\0\0\0\x80\0\0\0\x20")
        self.assertEqual(self.reader.poll(0, Target(7, 1)), ("unchanged", None))
        self.assertEqual(self.reader.poll(0, Target(7, 2)), ("waiting", None))

    def test_slot_isolation(self):
        self.reader.poll(0, 7)
        self.reader.poll(1, 8)
        self.publish(0, Target(7), (ticks() - 500) & 0xFFFFFFFF)
        self.publish(1, Target(8), ticks())
        self.assertEqual(self.reader.poll(0, 7), ("stale", None))
        self.assertEqual(self.reader.poll(1, 8)[0], "ready")
        self.publish(0, Target(7), ticks(), 3)
        self.assertEqual(self.reader.poll(0, 7), ("unsupported", None))
        self.assertEqual(self.reader.poll(1, 8), ("unchanged", None))

    def test_all_slots_can_request_independently(self):
        for i in range(CHANNELS):
            self.reader.poll(i, Target(i + 1, i))
        self.reader.poll(3, None)
        for i in range(CHANNELS):
            slot = SLOT.unpack_from(self.buffer, HEADER.size + i * SLOT.size)
            self.assertEqual(slot[1], 0 if i == 3 else i + 1)
        self.assertRaises(IndexError, self.reader.poll, CHANNELS, 1)

    def test_reacquire(self):
        """Discard stale IDs, reject blank probes and preserve healthy peers."""

        service = CaptureService(find_pid=lambda: 42)
        with patch("threading.Thread.start"):
            display = service.subscribe_candidates(
                lambda rows: [Target(r.id, 1) for r in rows],
                lambda image: image.bgra[0] == 7,
            )
            peer = service.subscribe(lambda rows: 8, lambda image: True)

        def poll(*ids):
            row = self.reader.catalog()[0]
            display._poll(self.reader, [row._replace(id=i) for i in ids])

        def publish(key, pixel):
            self.buffer[BASE] = bytes([pixel])
            self.publish(0, Target(key, 1), ticks())

        poll(7)
        publish(7, 7)
        poll(7)
        self.assertEqual(display.latest()[0], "ready")
        peer._poll(self.reader, [])
        self.publish(1, Target(8), ticks())
        peer._poll(self.reader, [])
        old_peer = peer.latest()[1]

        poll(20, 23)
        self.assertEqual(display.latest(), ("waiting", None))
        publish(20, 0)
        poll(20, 23)
        self.assertEqual(display.latest(), ("rejected", None))
        poll(20, 23)
        publish(23, 7)
        poll(20, 23)
        self.assertEqual(display.latest()[0], "ready")
        poll(20, 23, 25)
        self.assertEqual(self.reader.requests[0][1], Target(23, 1))
        self.assertIs(peer.latest()[1], old_peer)
        poll()
        self.assertIsNone(display.latest()[1])
        display._offline()
        with patch("backend.reshade.time.monotonic", return_value=1):
            poll(40, 41)
        with patch("backend.reshade.time.monotonic", return_value=2):
            poll(40, 41)
            poll(40, 41)
        self.assertEqual(self.reader.requests[0][1], Target(41, 1))
        self.publish(0, Target(41, 1), ticks(), 3)
        poll(41)
        poll(41)
        self.assertEqual(self.reader.requests[0][1], Target(0))
        poll(41)
        self.assertEqual(self.reader.requests[0][1], Target(41, 1))
        display.close()
        peer.close()

    def test_static_and_slow_channels(self):
        """A static screen stays selected even after a long redraw gap."""
        service = CaptureService()
        with patch("threading.Thread.start"):
            static = service.subscribe_candidates(
                lambda rows: [7, 8], bool, stale_ms=None
            )
            slow = service.subscribe(lambda rows: 8, bool, stale_ms=5000)
        with patch("backend.reshade.ticks", return_value=10000):
            for i, client in enumerate((static, slow)):
                client._poll(self.reader, self.reader.catalog())
                self.publish(i, Target(7 + i), 9000)
                client._poll(self.reader, self.reader.catalog())
                self.assertEqual(client.latest()[0], "ready")
        with patch("backend.reshade.ticks", return_value=30000):
            static._poll(self.reader, self.reader.catalog())
            self.assertEqual(static.latest()[0], "ready")
            self.assertEqual(slow.latest()[0], "stale")
            static._poll(self.reader, [])
            self.assertIsNone(static.latest()[1])
        for value in (0, -1, True, 1.2):
            self.assertRaises(ValueError, service.subscribe, bool, bool, stale_ms=value)
        static.close()
        slow.close()

    def test_wrong_abi(self):
        """Do not parse v4 headers as v5 even when dimensions are plausible."""
        HEADER.pack_into(self.buffer, 0, MAGIC, 4, 0, 0, 1, 1, 0, 0)
        self.assertRaises(Unavailable, self.reader.catalog)

    def test_slice_metadata(self):
        """Decode the absolute slice and context from the native entry layout."""
        ENTRY.pack_into(
            self.buffer, CATALOG, 7, 4096, 64, 28, 0, 1, 2, 5, 3, 4, 1, b"Tile"
        )
        (row,) = self.reader.catalog()
        self.assertEqual((row.name, row.slice, row.deferred), ("Tile", 4, 1))
