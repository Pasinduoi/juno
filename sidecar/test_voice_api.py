"""Checks how Juno starts, listens to and closes the voice program, using a small stand-in."""

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.modules["llama_cpp"] = None  # not needed here, and slow to load

import agent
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
        self.voice.listeners.clear()  # or it starts again for the next test
        self.voice.close()
        if self.voice._process:
            self.voice._process.wait(5)
            time.sleep(0.1)
        self.folder.cleanup()

    def wait(self, event: str) -> dict:
        end = time.monotonic() + 8
        while time.monotonic() < end:
            for e in self.heard:
                if e["event"] == event and e.get("do") != "set":  # the settings go first
                    return e
            time.sleep(0.02)
        self.fail(f"no {event} in {self.heard}")

    def test_orders_arrive_whole(self):
        self.voice.order({"do": "say", "text": "Caf\u00e9\nnext \"line\""})
        self.assertEqual(self.wait("got")["text"], "Caf\u00e9\nnext \"line\"")

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_a_file_in_use_does_not_stop_a_task(self):
        folder = Path(self.folder.name)
        before, agent.RUNS = agent.RUNS, folder
        try:
            run = agent.Run(agent.Manager(), {"id": "a", "steps": []})
            run.touch()
            with open(folder / "a.json", "rb"):  # in use for good: no error, and nothing left behind
                run.step("text", text="one")
                run.touch()
            self.assertEqual(list(folder.glob("*.tmp")), [])
            busy = open(folder / "a.json", "rb")
            threading.Timer(0.1, busy.close).start()  # in use for a moment: saved
            run.touch()
            self.assertEqual(agent._read_json(folder / "a.json", {})["steps"][0]["text"], "one")
        finally:
            agent.RUNS = before

    def test_settings(self):
        styles = voice_api.VOICE / "models" / "supertonic" / "voice_styles"
        styles.mkdir(parents=True)
        for name in ("F1", "F4"):
            (styles / f"{name}.json").write_text("{}")
        self.assertEqual((voice_api.get_settings()["voice"], voice_api.voices()), ("F4", ["F1", "F4"]))
        self.assertTrue(voice_api.sounds())
        whole, voice_api.voice = voice_api.voice, self.voice
        try:
            self.voice.order({"do": "say", "text": "hi"})
            self.wait("got")
            self.assertEqual([e for e in self.heard if e["event"] == "got"][0], {"event": "got", "do": "set", "voice": "F4", "speed": 1.05, "wake": False})
            self.heard.clear()
            voice_api.put_settings({"voice": "F1", "speed": 1.2})
            voice_api.put_settings({"flow": True})
            end = time.monotonic() + 5
            while not any(e.get("voice") == "F1" for e in self.heard) and time.monotonic() < end:
                time.sleep(0.02)
            self.assertIn({"event": "got", "do": "set", "voice": "F1", "speed": 1.2, "wake": False}, self.heard)
            for wrong in ({"voice": "M9"}, {"speed": 9}, {"talk_key": "j"}, {"talk_key": "ctrl+alt+k"}):
                with self.assertRaises(voice_api.HTTPException):
                    voice_api.put_settings(wrong)
        finally:
            voice_api.voice = whole
        saved = voice_api.load_settings()
        self.assertEqual((saved.voice, saved.speed, saved.flow, saved.talk_key), ("F1", 1.2, True, "ctrl+alt+j"))
        (voice_api.VOICE / "settings.json").write_text("broken")
        self.assertEqual(voice_api.load_settings().voice, "F4")

    def test_a_long_task_that_ends_is_said_out_loud(self):
        said, manager, talk = [], voice_api.manager, voice_api.talk
        whole = talk.announce, voice_api.installed
        talk.announce, voice_api.installed = lambda text, soon=False, run="": said.append(text), lambda: True
        try:
            for name, seconds, status in (("long", 90, "done"), ("short", 5, "done"), ("stopped", 90, "stopped")):
                manager.runs[name] = agent.Run(manager, {"id": name, "started": 100, "finished": 100 + seconds, "status": status, "result": "Saved it."})
                voice_api._on_agent(name, "done")
            # A quick reply in a conversation that began long ago is not a long task.
            manager.runs["reply"] = agent.Run(manager, {"id": "reply", "started": 100, "working_since": 1900, "finished": 1905, "status": "done", "result": "Hi."})
            voice_api._on_agent("reply", "done")
            voice_api._on_reminder({"text": "tea"}, False)
            self.assertEqual(said, ["Saved it.", "Reminder: tea."])
        finally:
            talk.announce, voice_api.installed = whole
            manager.runs.clear()

    def test_the_wake_word(self):
        styles = voice_api.VOICE / "models" / "supertonic" / "voice_styles"
        styles.mkdir(parents=True)
        (styles / "F4.json").write_text("{}")
        whole, voice_api.voice = voice_api.voice, self.voice
        sets = lambda: [e["wake"] for e in self.heard if e.get("do") == "set"]

        def until(ok):
            end = time.monotonic() + 8
            while not ok() and time.monotonic() < end:
                time.sleep(0.02)
            self.assertTrue(ok(), self.heard)
        try:
            voice_api.put_settings({"flow": True})
            self.assertIsNone(self.voice._process)  # nothing to wait for
            voice_api.put_settings({"wake": True})  # starts by itself
            until(lambda: sets() == [True])
            first = self.voice._process
            self.voice.close()  # unused for a while: starts afresh and waits again
            until(lambda: sets() == [True, True] and self.voice._process is not first)
            self.voice.listeners.clear()  # the window closed: the mic must too
            self.voice.settings_changed()
            self.voice.listeners.add(self.heard.append)
            self.voice.order({"do": "hush"})
            until(lambda: any(e.get("do") == "hush" for e in self.heard))
            self.assertFalse(self.voice._set()["wake"] is False)
        finally:
            voice_api.put_settings({"wake": False})
            voice_api.voice = whole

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
