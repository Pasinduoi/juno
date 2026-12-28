"""Checks the turns of a spoken conversation, without sound, a mic or a model."""

import sys
import unittest

sys.modules["llama_cpp"] = None  # not needed here, and slow to load

from agent_policy import Verdict, spoken_question
from voice_talk import Talk, means_end, means_stop, means_yes, summary


class Agent:
    def __init__(self):
        self.runs, self.got, self.refuse = {}, [], ""

    def add(self, text, voice):
        assert voice
        self.runs["r1"] = True
        self.got.append(text)
        return {"id": "r1"}

    def reply(self, run, text, over=""):
        if self.refuse:
            raise ValueError(self.refuse)
        self.got.append((text, over) if over else text)

    def prepare(self, run):
        self.ready = run

    def drop_prepared(self):
        self.ready = None

    def decide(self, approval, decision, note):
        self.got.append((approval, decision, note))

    def stop(self, run):
        self.got.append("STOP")


class Conversation(unittest.TestCase):
    def setUp(self):
        self.orders, self.agent = [], Agent()
        self.flow = False
        self.talk = Talk(lambda o, start=True: self.orders.append(o.get("text") or ("stop only" if o.get("stop_only") else o["do"])), self.agent, lambda e: None, lambda: self.flow)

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

    # ── the wake word ──

    def test_called_with_the_question(self):
        self.voice("waking")
        self.assertEqual((self.talk.phase, self.agent.ready), ("listening", ""))
        self.talk.tap()  # nothing to finish yet
        self.voice({"event": "woken", "called": True, "text": "What's the time?"})
        self.assertEqual((self.agent.got, self.talk.phase, self.orders), (["What's the time?"], "working", []))

    def test_called_by_name_only(self):
        self.voice("waking", {"event": "woken", "called": True, "text": ""})
        self.assertEqual((self.talk.phase, self.orders), ("starting", ["start"]))

    def test_it_was_not_the_name_after_all(self):
        self.voice("waking", {"event": "woken", "called": False, "text": ""})
        self.assertEqual((self.talk.phase, self.agent.got, self.agent.ready), ("off", [], None))

    def test_ended_before_the_sentence_was_over(self):
        self.voice("waking")
        self.talk.halt()
        self.voice({"event": "woken", "called": True, "text": "delete everything"})
        self.assertEqual((self.talk.phase, self.agent.got), ("off", []))

    def test_the_name_does_nothing_during_the_chats_mic_or_while_loading(self):
        self.voice("listening", "waking")
        self.assertEqual(self.talk.phase, "off")
        self.voice("idle")
        self.talk._usable = lambda: False
        self.voice("waking", {"event": "woken", "called": True, "text": "hello"})
        self.assertEqual((self.talk.phase, self.agent.got), ("off", []))
        self.assertIn("One moment, the model is still loading.\n", self.orders)

    # ── the end of a conversation ──

    def test_words_that_end_it(self):
        for text in ("Goodbye.", "Bye, Juno!", "Okay, thanks, that's all for now.", "That'll be all, thank you.", "No, I'm done, cheers.", "Good night, Juno.",
                     "Nothing else, thank you very much.", "Alright, see you later.", "Stop listening.", "Stop responding now.", "Thanks, Juno.", "Never mind.",
                     "End the conversation, please.", "I don't need anything else.", "Talk to you tomorrow.", "Go to sleep, Juno.", "Leave me alone.", "Right, that's it, thanks a lot.",
                     "You can stop now.", "I'm good, thanks.", "Bye-bye.", "Let's end this conversation.", "No thanks."):
            self.assertTrue(means_end(text), text)
        for text in ("Thanks, now open Notepad.", "That's all I know about it.", "I'm done with the report, print it.", "What's the time?", "Is that all?", "Say goodbye to Anna for me.",
                     "Send thanks to Tom.", "Good night's sleep tips?", "Never mind the music, what's the weather?", "Is there nothing else on Netflix?", "Okay.", "Yes.", "No.", "Right.", "",
                     "Good evening, Juno.", "Close the chat window in Discord.", "Tell me when you're done.", "How do you say thank you in Welsh?", "Forget that I like tea.", "Are we done?", "What time is good night?"):
            self.assertFalse(means_end(text), text)

    def test_done_means_silence(self):
        self.ask()
        self.agent_says(("text", "Done."), ("text_end",), ("done",))
        self.voice("speaking", "idle")
        self.hear("Okay, thanks, that's all.")
        self.assertEqual((self.talk.phase, self.agent.got), ("off", ["open notepad"]))
        self.assertEqual(self.orders[-3:], ["cancel", "hush", "say_end"])

    def test_stop_on_your_own_turn_ends_it(self):
        self.ask()
        self.agent_says(("done",))
        self.hear("Juno, stop.")
        self.assertEqual((self.talk.phase, self.agent.got), ("off", ["open notepad"]))

    def test_stop_after_pressing_the_mic_stops_the_work(self):
        self.ask()
        self.talk.tap()
        self.hear("Stop.")
        self.assertEqual((self.talk.phase, self.agent.got[-1]), ("off", "STOP"))

    def test_while_it_still_works(self):
        for text, phase, last in (("Thanks.", "working", "Thanks."), ("Never mind.", "off", "STOP"), ("That's all, thanks.", "off", "open notepad")):
            self.setUp()
            self.ask()
            self.talk.tap()
            self.hear(text)
            self.assertEqual((self.talk.phase, self.agent.got[-1]), (phase, last), text)

    def test_the_agent_understands_the_end(self):
        self.ask("right, I'm off to bed")
        self.agent_says(("end",), ("done",))
        self.assertEqual(self.talk.phase, "off")
        self.assertEqual(self.orders.count("start"), 1)  # it didn't listen again
        self.ask("turn off the lamp, then I'm off")
        self.agent_says(("text", "Lamp's off."), ("text_end",), ("end",), ("done",))
        self.assertEqual(self.talk.phase, "working")  # that is read first
        self.voice("speaking", "idle")
        self.assertEqual(self.talk.phase, "off")
        self.ask("hello again")
        self.agent_says(("done",))
        self.assertEqual(self.talk.phase, "starting")

    def test_talking_on_cancels_the_end(self):
        self.flow = True
        self.ask("I'm off")
        self.agent_says(("text", "Night."), ("text_end",), ("end",))
        self.voice("speaking")
        self.talk_over("wait, one more thing, what's the time?")
        self.agent_says(("done",))
        self.assertNotEqual(self.talk.phase, "off")

    def test_goodbye_to_a_question_is_a_no(self):
        for text, phase in (("Goodbye.", "off"), ("That's it.", "working"), ("No thanks.", "working")):
            self.setUp()
            self.ask()
            self.agent_says(("ask", "a1\nShall I?"))
            self.voice("speaking", "idle")
            self.hear(text)
            self.assertEqual((self.talk.phase, self.agent.got[-1]), (phase, ("a1", "deny", text)))

    def test_words_the_user_taught_are_a_request(self):
        class Taught:
            def teaches(self, words):
                return words == "good night"
        self.agent.memory = Taught()
        self.ask("Good night, Juno.")
        self.assertEqual((self.talk.phase, self.agent.got), ("working", ["Good night, Juno."]))
        self.agent_says(("done",))
        self.hear("Goodbye.")
        self.assertEqual(self.talk.phase, "off")

    def test_the_mark_is_never_passed_on(self):
        from agent import split_end
        said, held = "", ""
        for piece in ("Lamp's ", "off. <", "en", "d", ">", " a < b"):
            words, held = split_end(held + piece)
            said += words
        self.assertEqual(said + held, "Lamp's off.  a < b")

    # ── free flow ──

    def talk_over(self, text, over=""):
        self.voice("hearing", "transcribing", {"event": "said", "text": text, "over": over})

    def test_without_free_flow_only_juno_stop_is_heard_while_it_talks(self):
        self.ask()
        self.assertNotIn("stop only", self.orders)      # working: the mic is closed
        self.agent_says(("text", "Well, "), ("ask", "a1\nShall I?"), ("answered",), ("text", "ok"), ("text_end",))
        self.voice("speaking", "idle")
        self.agent_says(("done",))
        self.voice("speaking", "idle")
        self.assertNotIn("guard", self.orders)
        self.hear("tell me a story")
        self.agent_says(("text", "Once upon a time."), ("text_end",))
        self.assertEqual(self.orders[-3:], ["stop only", "Once upon a time.", "say_end"])
        self.voice("speaking", "idle")
        self.assertEqual((self.orders[-1], self.talk.phase), ("guard_off", "working"))
        self.agent_says(("text", "There was a very long tale."))
        self.voice("speaking", {"event": "said", "text": "Juno, stop", "over": "There was"})
        self.assertEqual((self.agent.got[-1], self.orders[-2:], self.talk.phase), ("STOP", ["hush", "say_end"], "off"))
        before = len(self.orders)
        self.voice("idle")
        self.agent_says(("text", " And more."), ("done",))
        self.assertEqual((len(self.orders), self.talk.phase), (before, "off"))      # not another word, and no mic

    def test_juno_stop_after_the_agent_is_done(self):
        self.ask()
        self.agent_says(("text", "A long answer."), ("text_end",), ("done",))
        self.voice("speaking", {"event": "said", "text": "Juno, stop", "over": "A long"}, "idle")
        self.assertEqual((self.agent.got, self.orders[-1], self.talk.phase), (["open notepad"], "say_end", "off"))

    def test_juno_stop_while_it_works_in_silence(self):
        for text, phase, last in (("Stop.", "off", "STOP"), ("Also open the calculator.", "working", "Also open the calculator."), ("", "working", "open notepad")):
            self.setUp()
            self.ask()
            self.voice("waking")
            self.assertEqual(self.talk.phase, "working")
            self.voice({"event": "woken", "called": bool(text), "text": text})
            self.assertEqual((self.talk.phase, self.agent.got[-1]), (phase, last))

    def test_juno_stop_instead_of_a_yes(self):
        self.ask()
        self.agent_says(("ask", "a1\nShall I send it?"))
        self.voice("speaking", "idle")
        self.hear("Juno, stop.")
        self.assertEqual((self.talk.phase, self.agent.got[-1]), ("off", "STOP"))
        self.assertNotIn("allow", str(self.agent.got))

    def test_juno_stop_for_work_that_went_on_after_the_conversation(self):
        self.ask()
        self.talk.end()
        self.voice("waking", {"event": "woken", "called": True, "text": "Stop."})
        self.assertEqual((self.talk.phase, self.agent.got[-1]), ("off", "STOP"))

    def test_juno_stop_run_into_one_word(self):
        self.voice("waking", "blurred")
        self.assertEqual(self.talk.phase, "listening")  # nothing to stop, so it was its name
        self.voice({"event": "woken", "called": True, "text": "open notepad"}, "waking", "blurred")
        self.assertEqual((self.talk.phase, self.agent.got), ("off", ["open notepad", "STOP"]))

    def test_what_counts_as_stop(self):
        for text in ("Stop.", "Juno, stop.", "Juno, stop it now, please.", "Okay, stop talking.", "Stop, stop, stop!", "Shut up.", "Stop everything.", "Hey Juno, be quiet."):
            self.assertTrue(means_stop(text), text)
        for text in ("Stop the music.", "Juno, stop the timer.", "Now, please.", "Juno.", "It.", "Don't stop.", "Is it quiet there?", "When does the bus stop?", ""):
            self.assertFalse(means_stop(text), text)

    def test_talking_over_it(self):
        self.flow = True
        self.ask()
        self.assertEqual(self.orders[-1], "guard")
        self.agent_says(("text", "Long "), ("text", "story."), ("text_end",), ("done",))
        self.voice("speaking", "hearing")
        self.assertEqual(self.talk.phase, "listening")
        self.voice("transcribing", {"event": "said", "text": "And tomorrow?", "over": "Long story."})
        self.assertEqual((self.agent.got[-1], self.talk.phase), (("And tomorrow?", "Long story."), "working"))
        self.assertEqual(self.orders[-3:], ["hush", "say_end", "guard"])
        self.voice("idle")
        self.agent_says(("text", "Tomorrow "), ("text", "is fine."))
        self.assertEqual(self.orders[-2:], ["Tomorrow ", "is fine."])

    def test_the_rest_of_what_you_talked_over_is_not_read(self):
        self.flow = True
        self.ask()
        self.agent_says(("text", "One, "))
        self.voice("speaking")
        self.talk_over("Only two.", "One,")
        self.agent_says(("text", "three, "), ("text_end",))
        self.voice("idle")
        self.agent_says(("text", "Two."))
        self.assertNotIn("three, ", self.orders)
        self.assertEqual(self.orders[-1], "Two.")

    def test_a_false_alarm_carries_on(self):
        self.flow = True
        self.ask()
        self.agent_says(("text", "Long story."), ("text_end",))
        self.voice("speaking", "hearing")
        self.agent_says(("text", "More."), ("text_end",), ("done",))  # meanwhile
        self.voice("transcribing", "resume")
        self.assertEqual(self.talk.phase, "speaking")
        self.voice("idle", "speaking", "idle")
        self.assertIn("More.\n", self.orders)
        self.assertEqual((self.talk.phase, self.orders[-1], len(self.agent.got)), ("starting", "start", 1))

    def test_stop_said_over_it(self):
        self.flow = True
        self.ask()
        self.agent_says(("text", "Long story."), ("text_end",), ("done",))
        self.voice("speaking")
        self.talk_over("Stop!")
        self.voice("idle")
        self.assertEqual((self.agent.got, self.orders[-1]), (["open notepad"], "say_end"))
        self.talk.tap()
        self.hear("write a poem")
        self.talk_over("Stop.")
        self.assertEqual(self.agent.got[-1], "STOP")
        self.agent_says(("done",))
        self.assertEqual(self.orders[-1], "say_end")

    def test_a_yes_from_before_the_question_does_not_count(self):
        self.flow = True
        self.ask()
        self.voice("hearing")
        self.agent_says(("ask", "a1\nShall I send it? Say yes or no."))
        self.voice("transcribing", {"event": "said", "text": "Yes, go on.", "over": ""})
        self.assertEqual(self.agent.got[-1], ("a1", "deny", "Yes, go on."))

    def test_it_can_not_hear_its_own_question(self):
        self.flow = True
        self.ask()
        self.agent_says(("ask", "a1\nShall I send it? Say yes or no."))
        self.assertIn("guard_off", self.orders)
        self.voice("speaking", "idle")
        self.assertEqual(self.orders[-1], "start")
        self.hear("Yes.")
        self.assertEqual((self.agent.got[-1], self.orders[-1]), (("a1", "allow", ""), "guard"))

    # ── news and the stop key ──

    def test_news_waits_for_a_quiet_moment(self):
        self.talk.announce("Reminder: tea.")
        self.assertEqual(self.orders, ["Reminder: tea.\n", "say_end"])
        self.voice("speaking")
        self.talk.announce("Reminder: cake.")
        self.assertEqual(len(self.orders), 2)
        self.voice("idle")
        self.assertEqual(self.orders[2], "Reminder: cake.\n")
        self.voice("speaking", "idle")
        self.ask()
        self.talk.announce("Your task is finished.")
        self.assertNotIn("Your task is finished.\n", self.orders)
        self.agent_says(("text", "Hi."), ("text_end",), ("done",))
        self.voice("speaking", "idle")
        self.assertEqual(self.orders[-2:], ["Your task is finished.\n", "say_end"])
        self.voice("speaking", "idle")
        self.assertEqual(self.orders[-1], "start")

    def test_a_reminder_does_not_wait_for_the_agent(self):
        self.ask()
        self.talk.announce("Reminder: tea.", soon=True)  # while it thinks
        self.assertEqual(self.orders[-2:], ["Reminder: tea.\n", "say_end"])
        self.agent_says(("text", "Found it."), ("text_end",))
        self.assertNotIn("Found it.", self.orders)
        self.voice("speaking", "idle")
        self.assertEqual(self.orders[-2:], ["Found it.\n", "say_end"])  # nothing of the answer is lost
        self.voice("speaking")
        self.talk.announce("Reminder: cake.", soon=True)  # not through a sentence
        self.assertNotIn("Reminder: cake.\n", self.orders)
        self.voice("idle")
        self.assertEqual(self.orders[-2:], ["Reminder: cake.\n", "say_end"])
        self.voice("speaking", "idle")
        self.assertEqual(self.talk.phase, "working")  # and it goes on
        self.agent_says(("done",))
        self.assertEqual(self.orders[-1], "start")

    def test_a_reminder_on_your_turn(self):
        self.talk.tap()
        self.voice("listening")
        self.talk.announce("Reminder: tea.", soon=True)
        self.assertEqual(self.orders[-4:], ["cancel", "stop only", "Reminder: tea.\n", "say_end"])
        self.voice("idle", "speaking", "idle")
        self.assertEqual(self.orders[-1], "start")  # then it is your turn again
        self.voice("listening", "began")
        self.talk.announce("Reminder: cake.", soon=True)  # you are saying something
        self.assertEqual(self.orders[-1], "start")
        self.voice("transcribing", {"event": "text", "text": "open notepad"}, "idle")
        self.assertEqual(self.agent.got, ["open notepad"])
        self.assertIn("Reminder: cake.\n", self.orders)

    def test_a_reminder_when_the_conversation_ends(self):
        self.ask()
        self.agent_says(("text", "Bye."), ("text_end",))
        self.voice("speaking")
        self.agent_says(("end",), ("done",))
        self.talk.announce("Reminder: tea.", soon=True)
        self.voice("idle")
        self.assertEqual((self.talk.phase, self.orders[-2:]), ("off", ["Reminder: tea.\n", "say_end"]))

    def test_a_reminder_while_it_asks_for_a_yes(self):
        self.ask()
        self.agent_says(("ask", "a1\nShall I send it?"))
        self.voice("speaking", "idle", "listening")
        self.talk.announce("Reminder: tea.", soon=True)
        self.voice("idle", "speaking", "idle")
        self.assertEqual(self.orders[-1], "start")
        self.hear("Yes.")
        self.assertEqual(self.agent.got[-1], ("a1", "allow", ""))

    def test_what_is_said_about_a_finished_task(self):
        self.assertEqual(summary({"status": "done", "result": "**Saved** 3 files.\n\n" + "Long. " * 90})[:15], "Saved 3 files. ")
        self.assertEqual(summary({"status": "done", "result": ""}), "That's done.")
        self.assertLess(len(summary({"status": "done", "result": "word " * 900})), 330)
        self.assertEqual(summary({"status": "stopped", "result": "x"}), "")

    def test_the_stop_key(self):
        self.ask()
        self.talk.halt()
        self.assertEqual((self.talk.phase, self.agent.got[-1]), ("off", "STOP"))
        self.assertEqual(self.orders[-3:], ["cancel", "hush", "say_end"])

    def test_it_gets_ready_while_you_talk(self):
        self.talk.tap()
        self.assertEqual(self.agent.ready, "")
        self.hear("hi")
        self.agent_says(("done",))
        self.assertEqual(self.agent.ready, "r1")
        self.talk.end()
        self.assertIsNone(self.agent.ready)

    # ── turns ──

    def test_a_whole_turn_and_the_next(self):
        self.ask()
        self.assertEqual((self.agent.got, self.talk.phase), (["open notepad"], "working"))
        self.agent_says(("text", "It's "), ("text", "open."), ("text_end",))
        self.voice("speaking")
        self.assertEqual(self.talk.phase, "speaking")
        self.agent_says(("done",))
        self.assertEqual(self.orders, ["start", "stop only", "It's ", "open.", "say_end"])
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
        self.assertEqual((self.agent.got, self.talk.phase), (["open notepad"], "off"))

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
            self.hear("and now close it")
            self.assertEqual(self.agent.got[-1], "and now close it")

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
