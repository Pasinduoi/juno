"""Checks reminders, the lights, the hotkeys and the screen rule. No real bridge and no sound."""

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.modules["llama_cpp"] = None  # not needed here, and slow to load

import httpx

import hue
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


class Bridge:
    """Answers like a Hue Bridge."""

    def __init__(self):
        self.pressed, self.sent, self.keys = False, [], {"old"}
        state = lambda on: {"on": on, "bri": 127, "reachable": True}
        self.lights = {"1": {"name": "Desk lamp", "state": state(True)}, "2": {"name": "Ceiling", "state": state(False)}}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, body = request.url.path.removeprefix("/api").strip("/"), json.loads(request.content or b"null")
        if not path:
            if not self.pressed:
                return self.error(101, "link button not pressed")
            self.keys.add("new")
            return httpx.Response(200, json=[{"success": {"username": "new"}}])
        key, _, path = path.partition("/")
        if key not in self.keys:
            return self.error(1, "unauthorized user")
        if request.method == "PUT":
            self.sent.append((path, body))
            return httpx.Response(200, json=[{"success": {}}])
        return httpx.Response(200, json={
            "lights": self.lights,
            "groups": {"1": {"name": "Bedroom", "type": "Room", "lights": ["1", "2"]}, "9": {"name": "TV", "type": "Entertainment", "lights": ["1"]}},
            "scenes": {"s1": {"name": "Relax", "group": "1"}},
        }[path])

    @staticmethod
    def error(kind, text):
        return httpx.Response(200, json=[{"error": {"type": kind, "description": text}}])


class LightTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.file, self.bridge = Path(self.folder.name) / "hue.json", Bridge()
        self.hue = hue.Hue(self.file, httpx.Client(transport=httpx.MockTransport(self.bridge)))
        self.hue._find = lambda: "192.168.1.5"

    def tearDown(self):
        self.folder.cleanup()

    def known(self):
        self.file.write_text('{"address": "192.168.1.5", "key": "old"}')

    def test_the_first_time_needs_the_button(self):
        with self.assertRaisesRegex(hue.HueError, "round button"):
            self.hue.use(on=True)
        self.assertFalse(self.file.exists())
        self.bridge.pressed = True
        self.assertEqual(self.hue.use(on=True), "All lights: done.")
        self.assertEqual(json.loads(self.file.read_text())["key"], "new")

    def test_a_forgotten_key_starts_over(self):
        self.known()
        self.bridge.keys.clear()
        with self.assertRaisesRegex(hue.HueError, "round button"):
            self.hue.use(on=True)

    def test_what_is_sent(self):
        self.known()
        for args, sent in (
            (dict(name="my bedroom", on=False), ("groups/1/action", {"on": False})),
            (dict(name="the desk light", brightness=50), ("lights/1/state", {"on": True, "bri": 127})),
            (dict(name="desk lamp", brightness=0), ("lights/1/state", {"on": False})),
            (dict(colour="Blue"), ("groups/0/action", {"on": True, "hue": 41634, "sat": 254})),
            (dict(name="ceiling", colour="warm white", brightness=10), ("lights/2/state", {"on": True, "bri": 25, "ct": 400})),
            (dict(name="bedroom", scene="relax"), ("groups/1/action", {"scene": "s1"})),
        ):
            self.assertIn("done", self.hue.use(**args))
            self.assertEqual(self.bridge.sent[-1], sent)

    def test_listing_and_mistakes(self):
        self.known()
        text = self.hue.use()
        self.assertIn("Room Bedroom: Desk lamp, Ceiling", text)
        self.assertIn("Light Desk lamp: on, 50%", text)
        for args, says in ((dict(name="garage", on=True), "Bedroom"), (dict(scene="party"), "Relax"), (dict(colour="beige-ish"), "hex")):
            with self.assertRaisesRegex(hue.HueError, says):
                self.hue.use(**args)
        self.assertEqual(self.bridge.sent, [])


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
            self.assertEqual(judge(ctx, "lights", {"name": "Desk", "on": False}).target, "Desk, off")
            self.assertEqual(judge(ctx, "remind", {"text": "tea"}).decision, "allow")


if __name__ == "__main__":
    unittest.main()
