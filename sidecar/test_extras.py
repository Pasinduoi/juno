"""Checks reminders, the lights, the hotkeys and the screen rule. No real lamp and no sound."""

import json
import sys
import tempfile
import time
import types
import unittest
from unittest import mock
from pathlib import Path

sys.modules["llama_cpp"] = None  # not needed here, and slow to load


import agent
import lamps
import screen_border
from agent_desktop import hidden_parts
from agent_policy import Context, judge
from hotkeys import Hotkeys, parse
from reminders import Reminders, spoken, when


class ReminderTest(unittest.TestCase):
    def setUp(self):
        self.saved, self.rang = [], []
        self.reminders = Reminders(lambda: [dict(i) for i in self.saved], lambda items: self.saved.__setitem__(slice(None), items))
        self.reminders.tell = lambda item, late: self.rang.append((item["text"], late))

    def test_times(self):
        now = time.mktime((2026, 12, 26, 15, 0, 0, 0, 0, -1))
        self.assertEqual(when(20, "", now) - now, 1200)
        self.assertEqual(spoken(when(None, "18:30", now), now), "today at 18:30")
        self.assertEqual(spoken(when(None, "9:05", now), now), "tomorrow at 09:05")
        self.assertEqual(spoken(when(None, "2026-12-31T09:00", now), now), "on Thursday 31 December at 09:00")
        for wrong in ((0, ""), (None, "soon"), (None, "2020-01-01 09:00"), (None, "25:00"), (9e9, "")):
            self.assertRaises(ValueError, when, *wrong, now)

    def test_it_rings_once_and_stays_until_closed(self):
        self.assertIn("call mum", self.reminders.add("call mum", 0.02))
        self.reminders.add("tea", 60)
        self.reminders.ring()
        self.assertEqual(self.rang, [])
        time.sleep(1.3)
        self.reminders.ring()
        self.reminders.ring()
        self.assertEqual(self.rang, [("call mum", False)])
        self.assertNotIn("call mum", self.reminders.list())
        self.reminders.remove(self.reminders.items[0]["id"])
        self.assertEqual([i["text"] for i in self.saved], ["tea"])
        self.assertRaises(ValueError, self.reminders.remove, "nope")

    def test_it_is_late_when_juno_was_closed(self):
        self.saved.append({"id": "a", "text": "bins", "at": time.time() - 900, "rang": False})
        self.reminders.start()
        self.reminders.ring()
        self.assertEqual(self.rang, [("bins", True)])


class FakeLamp:
    """Answers like a Hue lamp over Bluetooth."""

    def __init__(self):
        self.now, self.is_connected, self.connects, self.trusts, self.there, self.lost = {2: b"\0", 3: b"\x7f", 4: b"\xc6\x01"}, False, 0, True, True, 0

    async def connect(self):
        if not self.there:
            raise OSError("not there")
        self.is_connected, self.connects = True, self.connects + 1

    async def disconnect(self):
        self.is_connected = False

    async def pair(self):
        raise OSError("refused")

    def _check(self):
        if self.lost or not self.trusts:
            self.lost = max(0, self.lost - 1)
            raise OSError("lost")

    async def read_gatt_char(self, what):
        self._check()
        return self.now[int(what[9:13], 16)]

    async def write_gatt_char(self, what, value, response):
        self._check()
        self.now[int(what[9:13], 16)] = value


class LampTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.lamp, self.searches, self.found = FakeLamp(), 0, {"AA:BB": "Hue ambiance lamp"}
        self.file = Path(self.folder.name) / "lamps.json"

        async def search():
            self.searches += 1
            return self.found
        self.lamps = lamps.Lamps(self.file, search, lambda address, name: self.lamp)

    def tearDown(self):
        self.folder.cleanup()

    def test_it_searches_once_and_stays_connected(self):
        self.assertEqual(self.lamps.use(on=True), "Hue ambiance lamp: on now.")
        self.assertEqual(self.lamps.use("bedroom", brightness=50), "Hue ambiance lamp: on, 50% now.")
        self.assertEqual((self.searches, self.lamp.connects, self.lamp.now[3]), (1, 1, bytes([127])))

    def test_what_is_sent(self):
        for args, now in ((dict(brightness=100), (1, 254, 454)), (dict(change="dimmer"), (1, 190, 454)), (dict(change="cooler"), (1, 190, 384)),
                          (dict(white="Daylight", brightness=1), (1, 3, 160)), (dict(change="cooler"), (1, 3, 153)), (dict(change="dimmer"), (1, 3, 153)),
                          (dict(brightness=0), (0, 3, 153)), (dict(change="brighter"), (1, 66, 153)), (dict(change="warmer and brighter"), (1, 130, 223)), (dict(on=False), (0, 130, 223))):
            self.lamps.use(**args)
            self.assertEqual(tuple(int.from_bytes(self.lamp.now[i], "little") for i in (2, 3, 4)), now, args)
        self.assertEqual(self.lamps.use(), "Hue ambiance lamp: off")

    def test_a_lost_connection_is_made_again(self):
        self.lamps.use(on=True)
        self.lamp.lost = 1
        self.assertIn("off", self.lamps.use(on=False))
        self.assertEqual((self.lamp.connects, self.searches), (2, 1))

    def test_what_goes_wrong_is_said(self):
        self.lamp.trusts = False
        with self.assertRaisesRegex(lamps.LampError, "doesn't accept this PC"):
            self.lamps.use(on=True)
        self.assertFalse(self.file.exists())
        self.lamp.trusts = True
        self.lamps.use(on=True)
        self.lamp.there = self.lamp.is_connected = False
        with self.assertRaisesRegex(lamps.LampError, "didn't answer"):
            self.lamps.use(on=True)
        with self.assertRaisesRegex(lamps.LampError, "only does white"):
            self.lamps.use(white="red")
        self.found = {}
        with self.assertRaisesRegex(lamps.LampError, "No Hue lamp"):
            self.lamps.use(search=True)

    def test_it_wakes_only_when_a_light_is_mentioned(self):
        self.lamps.wake("turn the lamp on")
        self.assertIsNone(self.lamps._loop)  # nothing known yet, so nothing to do
        self.file.write_text('{"AA:BB": "Hue lamp"}')
        self.lamps.wake("what's the weather")
        self.assertIsNone(self.lamps._loop)
        self.lamps.wake("Lights off, please")
        self.assertIn("off", self.lamps.use(on=False))
        self.assertEqual((self.lamp.connects, self.searches), (1, 0))


class BorderTest(unittest.TestCase):
    def setUp(self):
        self.glow = screen_border.Glow(400, 300, 72, 1.0)

    def test_the_sides_fit_together(self):
        for at in (0, 7, 1399, 1400, 5000):
            self.assertEqual([s.size for s in self.glow.sides(at)], [(400, 72), (72, 156), (400, 72), (72, 156)])
        self.assertEqual([s.tobytes() for s in self.glow.sides(3)], [s.tobytes() for s in self.glow.sides(3 + 1400)])
        self.assertNotEqual(self.glow.sides(0)[0].tobytes(), self.glow.sides(300)[0].tobytes())

    def test_it_fades_inwards_on_every_side(self):
        solid = lambda picture: picture.getchannel("A").resize((1, 1), 4).getpixel((0, 0))  # noqa: E731 - the average
        top, right, bottom, left = self.glow.sides(100)
        for edge, inside in (((top, (99, 0, 300, 4)), (99, 60, 300, 72)), ((bottom, (99, 68, 300, 72)), (99, 0, 300, 12)),
                             ((right, (68, 0, 72, 156)), (0, 0, 12, 156)), ((left, (0, 0, 4, 156)), (60, 0, 72, 156))):
            picture, box = edge
            self.assertGreater(solid(picture.crop(box)), 15)
            self.assertLess(solid(picture.crop(inside)), 4)

    def test_the_colours_are_valid(self):
        for picture in self.glow.sides(50):
            b, g, r, a = (c.tobytes() for c in picture.split())
            self.assertTrue(all(max(dot) <= alpha for *dot, alpha in zip(b, g, r, a)))

    def test_only_while_it_uses_an_app(self):
        run = types.SimpleNamespace(_stopping=None, ctx=types.SimpleNamespace(desktop=types.SimpleNamespace(hwnd=5)))
        with mock.patch.object(agent, "BORDER") as border:
            agent.Run._mark_screen(run, "web_search")
            border.show.assert_not_called()
            agent.Run._mark_screen(run, "click")
            border.show.assert_called_once_with(5, run)
            run._stopping = "stopped"
            agent.Run._mark_screen(run, "click")
            border.show.assert_called_once()


class RuleTest(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(parse("Ctrl+Alt+J"), (3, 0x4A))
        self.assertEqual(parse("f9"), (0, 0x78))
        self.assertIsNone(parse(""))
        for wrong in ("j", "shift+j", "ctrl+", "ctrl+ctrl+j", "ctrl+nope", "enter"):
            self.assertRaises(ValueError, parse, wrong)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_a_key_another_app_has(self):
        import ctypes
        first, second, pressed = Hotkeys(), Hotkeys(), []
        first.use({"talk": ("ctrl+alt+shift+f22", lambda: pressed.append(1))})
        second.use({"talk": ("ctrl+alt+shift+f22", print), "stop": ("ctrl+alt+shift+f21", print)})
        self.assertEqual((first.refused, second.refused), ([], ["talk"]))
        ctypes.windll.user32.PostThreadMessageW(first._thread, 0x0312, 1, 0)  # as when the key is pressed
        time.sleep(0.2)
        self.assertEqual(pressed, [1])
        first.use({})
        second.use({"talk": ("ctrl+alt+shift+f22", print)})
        self.assertEqual(second.refused, [])
        second.use({})

    def test_levels(self):
        for level, screen in (("ask", "ask"), ("folder", "ask"), ("full", "allow")):
            ctx = Context(folders=[Path.home()], level=level)
            verdict = judge(ctx, "see_screen", {})
            self.assertIn(verdict.decision, (screen, "deny"))  # deny: a password manager is in front
            self.assertEqual(judge(ctx, "lights", {"on": False}).target, "Lamp, off")
            self.assertEqual(judge(ctx, "remind", {"text": "tea"}).decision, "allow")

    def test_private_windows_are_blacked_out_on_every_monitor(self):
        left, right = (-100, 0, 0, 100), (0, 0, 100, 100)
        secret, app = "a password manager", ""
        black = lambda monitor, *windows: (lambda m: sum(m.convert("L").getdata()) // 255 if m else 0)(hidden_parts(monitor, list(windows)))  # noqa: E731
        vault = ((-20, 10, 30, 20), "Vault", secret, False)  # across both monitors
        self.assertEqual((black(left, vault), black(right, vault)), (200, 300))
        cover = ((0, 0, 100, 100), "Browser", app, False)
        self.assertEqual(black(right, cover, vault), 0)       # a window in front hides it already
        self.assertEqual(black(right, vault, cover), 300)     # behind it, that doesn't help
        self.assertEqual(black(right, (*cover[:3], True), vault), 300)  # nor does a see-through one


if __name__ == "__main__":
    unittest.main()
