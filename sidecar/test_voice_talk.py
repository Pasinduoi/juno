"""Checks the turns of a spoken conversation, without sound, a mic or a model."""

import sys
import unittest

sys.modules["llama_cpp"] = None  # not needed here, and slow to load

from agent_policy import Verdict, spoken_question
from voice_talk import Talk, means_yes


class Agent:
    def __init__(self):
        self.runs, self.got, self.refuse = {}, [], ""

    def add(self, text, voice):
        assert voice
        self.runs["r1"] = True
        self.got.append(text)
        return {"id": "r1"}

    def reply(self, run, text):
        if self.refuse:
            raise ValueError(self.refuse)
        self.got.append(text)

    def decide(self, approval, decision, note):
        self.got.append((approval, decision, note))

    def stop(self, run):
        self.got.append("STOP")


class Conversation(unittest.TestCase):
    def setUp(self):
        self.orders, self.agent = [], Agent()
        self.talk = Talk(lambda o, start=True: self.orders.append(o.get("text") or o["do"]), self.agent, lambda e: None)

    def voice(self, *events):
        for e in events:
            self.talk.on_voice({"event": e} if isinstance(e, str) else e)

    def hear(self, text):
        self.voice("listening", "transcribing", {"event": "text", "text": text}, "idle")

    def agent_says(self, *kinds):
        for kind, *text in kinds:
            self.talk.on_agent("r1", kind, *text)

    def ask(self, text="open notepad"):
        self.talk.tap()
        self.hear(text)

    def test_a_whole_turn_and_the_next(self):
        self.ask()
        self.assertEqual((self.agent.got, self.talk.phase), (["open notepad"], "working"))
        self.agent_says(("text", "It's "), ("text", "open."), ("text_end",))
        self.voice("speaking")
        self.assertEqual(self.talk.phase, "speaking")
        self.agent_says(("done",))
        self.assertEqual(self.orders, ["start", "It's ", "open.", "say_end"])
        self.voice("idle")
        self.assertEqual((self.orders[-1], self.talk.phase), ("start", "starting"))
        self.hear("now close it")
        self.assertEqual(self.agent.got, ["open notepad", "now close it"])

    def test_words_between_steps_wait_for_each_other(self):
        self.ask()
        self.agent_says(("text", "Opening it."), ("text_end",))
        self.voice("speaking")
        self.agent_says(("text", "Done."), ("text_end",), ("done",))
        self.assertNotIn("Done.\n", self.orders)
        self.voice("idle")
        self.assertEqual(self.orders[-2:], ["Done.\n", "say_end"])
        self.voice("speaking", "idle")
        self.assertEqual(self.talk.phase, "starting")

    def test_it_goes_back_to_working_when_it_has_spoken(self):
        self.ask()
        self.agent_says(("text", "One moment."), ("text_end",))
        self.voice("speaking", "idle")
        self.assertEqual(self.talk.phase, "working")
        self.assertEqual(self.orders.count("start"), 1)

    def test_interrupting(self):
        self.ask()
        self.agent_says(("text", "Well, "))
        self.voice("speaking")
        self.talk.tap()
        self.assertEqual(self.orders[-2:], ["say_end", "start"])
        self.agent_says(("text", "you see"), ("text_end",), ("done",))
        self.voice("idle")  # late, from the reading that was cut off
        self.assertEqual((self.orders[-1], self.talk.phase), ("start", "starting"))
        self.hear("never mind")
        self.assertEqual(self.agent.got[-1], "never mind")

    def test_interrupting_by_accident_carries_on(self):
        self.ask()
        self.talk.tap()
        self.voice("listening", "transcribing", "nothing_heard", "idle")
        self.assertEqual(self.talk.phase, "working")
        self.agent_says(("text", "Done."))
        self.assertEqual(self.orders[-1], "Done.")

    def test_quiet_turns_the_mic_off(self):
        self.talk.tap()
        self.voice("listening", "transcribing", "nothing_heard", "idle")
        self.assertEqual(self.talk.phase, "starting")
        self.voice("listening", "transcribing", "nothing_heard", "idle")
        self.assertEqual(self.talk.phase, "off")
        self.assertIn("quiet", self.talk.note)
        self.assertEqual(self.orders[-3:], ["cancel", "hush", "say_end"])

    def test_goodbye_and_end(self):
        self.ask("Goodbye, Juno!")
        self.assertEqual((self.talk.phase, self.agent.got), ("off", []))
        self.agent_says(("text", "still here"), ("done",))
        self.assertNotIn("still here", self.orders)
        self.assertFalse(self.talk.on_voice({"event": "text", "text": "for the chat"}))

    def test_stop(self):
        self.ask()
        self.agent_says(("text", "First, "))
        self.talk.stop()
        self.assertEqual((self.orders[-2:], self.agent.got[-1]), (["hush", "say_end"], "STOP"))
        self.agent_says(("done",))
        self.voice("idle")
        self.assertEqual(self.talk.phase, "starting")

    def test_errors(self):
        self.ask()
        self.agent_says(("done", "The model isn't ready."))
        self.assertEqual(self.orders[-2:], ["The model isn't ready.", "say_end"])
        self.voice("speaking", "idle")
        self.voice({"event": "error", "message": "No mic."}, "idle")
        self.assertEqual((self.talk.phase, self.talk.note), ("off", "No mic."))

    def test_the_agent_may_refuse_a_message(self):
        self.ask()
        self.agent.refuse = "Wait for this task to start or stop first."
        self.talk.tap()
        self.hear("and also")
        self.assertEqual((self.talk.phase, self.talk.note), ("working", self.agent.refuse))

    def test_questions_are_only_answered_on_the_screen(self):
        self.ask()
        self.agent_says(("ask", "a1\n"))
        self.assertIn("screen", self.orders[-2])
        self.voice("speaking", "idle")
        self.assertEqual(self.talk.phase, "working")

    def test_a_spoken_yes_or_no(self):
        for answer, decision in (("Yes, go ahead.", ("a1", "allow", "")), ("Yes, but not that one.", ("a1", "deny", "Yes, but not that one."))):
            self.setUp()
            self.ask()
            self.agent_says(("ask", "a1\nI'm about to delete it. Shall I?"))
            self.voice("speaking", "idle")
            self.assertEqual(self.talk.phase, "starting")
            self.hear(answer)
            self.assertEqual(self.agent.got[-1], decision)
            self.agent_says(("answered",), ("text", "Right."), ("text_end",), ("done",))
            self.voice("speaking", "idle")
            self.hear("thanks")
            self.assertEqual(self.agent.got[-1], "thanks")

    def test_no_answer_is_not_a_yes(self):
        self.ask()
        self.agent_says(("ask", "a1\nShall I?"))
        self.voice("speaking", "idle", *["listening", "transcribing", "nothing_heard", "idle"] * 2)
        self.assertEqual((self.talk.phase, self.agent.got), ("off", ["open notepad"]))

    def test_answering_with_the_buttons(self):
        self.ask()
        self.agent_says(("ask", "a1\nShall I?"))
        self.voice("speaking", "idle", "listening")
        self.agent_says(("answered",))
        self.assertEqual((self.orders[-1], self.talk.phase), ("cancel", "working"))
        self.agent_says(("text", "Done."), ("text_end",))
        self.voice("idle")
        self.assertEqual(self.talk.phase, "working")
        self.voice("speaking", "idle")
        self.agent_says(("done",))
        self.assertEqual(self.talk.phase, "starting")

    def test_what_counts_as_yes(self):
        for text in ("Yes.", "Yeah, do it", "OK", "Go ahead.", "Sure, send it."):
            self.assertTrue(means_yes(text), text)
        for text in ("No.", "Yes, wait", "What?", "Not yet", "Yesterday", "OK but change the name", "", "Who is Ben?", "Don't do it"):
            self.assertFalse(means_yes(text), text)

    def test_what_is_asked_about(self):
        def asks(command):
            return spoken_question("powershell", {"command": command}, Verdict("allow", "", command))
        for command in ("Remove-Item 'C:\\x\\Shopping.txt' -Force", "del a.txt", "gci *.log | rm", "[IO.File]::Delete('a')", "Stop-Computer",
                        "Invoke-RestMethod https://x.y -Method Post", "git push", "format d:"):
            self.assertTrue(asks(command), command)
        for command in ("Get-ChildItem | Format-Table", "Get-Date -Format yyyy", "Get-Content notes.txt", "Get-Item model.gguf", "New-Item a.txt"):
            self.assertFalse(asks(command), command)
        self.assertIn("Shopping.txt", asks("Remove-Item -LiteralPath \"C:\\Users\\x\\Juno\\Shopping.txt\" -Force"))
        card = "Press enter in Discord\nWhere: @Ben - Discord\n\nI'm running late"
        sent = spoken_question("press_keys", {}, Verdict("allow", "", card, clears=(1, True, card)))
        self.assertTrue("Discord" in sent and "@Ben" in sent and "running late" in sent, sent)
        self.assertEqual(spoken_question("click", {}, Verdict("allow", "", "Click OK", clears=(1, False, ""))), "")


if __name__ == "__main__":
    unittest.main()
