"""Checks how Juno starts, listens to and closes the voice program, using a small stand-in."""

import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.modules["llama_cpp"] = None  # not needed here, and slow to load

import voice_api

STAND_IN = """
import json, sys
def tell(**e): print(json.dumps(e), flush=True)
tell(event="ready")
for line in sys.stdin:
    order = json.loads(line)
    if order["do"] == "close": break
    if order["do"] == "say" and order["text"] == "crash": sys.exit(3)
    tell(event="got", **order)
    if order["do"] == "stop": tell(event="idle")
"""


class VoiceTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        program = Path(self.folder.name) / "voice.py"
        program.write_text(STAND_IN, "utf-8")
        voice_api.VOICE, voice_api.COMMAND = Path(self.folder.name), [sys.executable, str(program)]
        self.voice, self.heard = voice_api.VoiceProcess(), []
        self.voice.listeners.add(self.heard.append)

    def tearDown(self):
        self.voice.close()
        if self.voice._process:
            self.voice._process.wait(5)
            time.sleep(0.1)
        self.folder.cleanup()

    def wait(self, event: str) -> dict:
        end = time.monotonic() + 8
        while time.monotonic() < end:
            for e in self.heard:
                if e["event"] == event:
                    return e
            time.sleep(0.02)
        self.fail(f"no {event} in {self.heard}")

    def test_orders_arrive_whole(self):
        self.voice.order({"do": "say", "text": "Caf\u00e9\nnext \"line\""})
        self.assertEqual(self.wait("got")["text"], "Caf\u00e9\nnext \"line\"")

    def test_the_voice_page_can_start_a_conversation(self):
        whole, manager = voice_api.voice, voice_api.manager
        voice_api.talk._order, voice_api.installed = self.voice.order, lambda: True
        manager.state, before = lambda: {"usable": True}, manager.state
        try:
            self.assertEqual(voice_api.talking(voice_api.TalkOrder(do="tap"))["phase"], "starting")
            self.assertEqual(self.wait("got")["do"], "start")
            self.assertEqual(voice_api.talking(voice_api.TalkOrder(do="end"))["phase"], "off")
        finally:
            manager.state, voice_api.talk._order = before, whole.order

    def test_leftover_orders_do_not_start_it(self):
        self.voice.order({"do": "say_end"}, start=False)
        self.assertIsNone(self.voice._process)

    def test_a_crash_is_reported_and_it_starts_again(self):
        self.voice.order({"do": "say", "text": "crash"})
        self.assertIn("unexpectedly", self.wait("error")["message"])
        self.heard.clear()
        self.voice.order({"do": "start"})
        self.wait("got")

    def test_it_closes_when_unused(self):
        voice_api.UNUSED_SECONDS, before = 0.2, voice_api.UNUSED_SECONDS
        try:
            self.voice.order({"do": "stop"})
            self.assertEqual(self.voice._process.wait(5), 0)
            self.assertNotIn("error", [e["event"] for e in self.heard])
        finally:
            voice_api.UNUSED_SECONDS = before


if __name__ == "__main__":
    unittest.main()
