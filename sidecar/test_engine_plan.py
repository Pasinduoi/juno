"""Checks for the split between graphics card and memory. Run: python sidecar/test_engine_plan.py"""

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.modules["llama_cpp"] = None  # not needed here, and slow to load

import engine_plan as plan
import strata_server as strata

MIB = 1024 * 1024


def gguf(path: Path, tensors: dict[str, int]) -> None:
    """A GGUF file with only a header; the sizes come from the offsets and the file length."""
    text = lambda s: struct.pack("<Q", len(s)) + s.encode()
    keys = [
        text("general.architecture") + struct.pack("<I", 8) + text("qwen4exp"),
        text("tokens") + struct.pack("<IIQ", 9, 8, 2) + text("a") + text("bc"),
        text("numbers") + struct.pack("<IIQ", 9, 5, 3) + bytes(12),
        text("scale") + struct.pack("<If", 6, 1.0),
    ]
    head = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(keys)) + b"".join(keys)
    offset = 0
    for name, size in tensors.items():
        head += text(name) + struct.pack("<IQIQ", 1, size, 0, offset)
        offset += size
    head += bytes(-len(head) % 32)
    with open(path, "wb") as f:
        f.write(head)
        f.truncate(len(head) + offset)


class ExpertLayers(unittest.TestCase):
    def test_reads_every_shard_and_skips_the_drafting_layer(self):
        with tempfile.TemporaryDirectory() as folder:
            first = Path(folder) / "m-00001-of-00002.gguf"
            gguf(first, {"blk.0.ffn_up_exps.weight": 2 * MIB, "blk.0.attn_q.weight": MIB,
                         "blk.0.ffn_down_exps.weight": 3 * MIB, "blk.1.ffn_up_exps.weight": 4 * MIB})
            gguf(Path(folder) / "m-00002-of-00002.gguf",
                 {"blk.2.ffn_up_exps.weight": 7 * MIB, "blk.2.nextn.eh_proj.weight": MIB})
            self.assertEqual(plan.expert_layers(first), [5, 4])

    def test_other_files_give_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            dense, broken = Path(folder) / "dense.gguf", Path(folder) / "broken.gguf"
            gguf(dense, {"blk.0.ffn_up.weight": MIB})
            broken.write_bytes(b"GGUF\x03")
            for path in (dense, broken, Path(folder) / "missing.gguf"):
                self.assertEqual(plan.expert_layers(path), [])


class LayersInMemory(unittest.TestCase):
    experts = [416] * 40

    def test_more_free_memory_keeps_more_layers_there(self):
        counts = [plan.layers_in_memory(self.experts, ram, 11200, 1024) for ram in (16000, 18000, 30000)]
        self.assertEqual(counts, sorted(counts))
        self.assertEqual(counts[-1], 40)

    def test_always_leaves_room_for_other_apps(self):
        for ram in range(8000, 32000, 500):
            count = plan.layers_in_memory(self.experts, ram, 11200, 1024)
            if count is not None:
                self.assertLessEqual(count * 416 + plan.KEEP_RAM_MIB, ram)
                self.assertLessEqual((40 - count) * 416 + plan.CARD_BASE_MIB + 1024, 11200)

    def test_gives_up_when_nothing_fits(self):
        self.assertIsNone(plan.layers_in_memory(self.experts, 9000, 11200, 1024))
        self.assertIsNone(plan.layers_in_memory(self.experts, 30000, 0, 1024))


class Strata(unittest.TestCase):
    def test_copies_what_fits_and_gives_up_below_that(self):
        self.assertEqual(strata.memory_copy_mib(11264, 30000), 11264)
        some = strata.memory_copy_mib(11264, 15000)
        self.assertLess(some, 11264)
        self.assertLessEqual(some + plan.KEEP_RAM_MIB, 15000)
        self.assertIsNone(strata.memory_copy_mib(11264, 10000))

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_only_prepared_models_with_all_their_files_use_it(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "strata.py").touch()
            files = {name: folder / name for name in ("model.gguf", "pack", "trunk", "table")}
            for path in files.values():
                path.touch()
            settings = {"own_gguf_files": {"shard1": str(files["model.gguf"])},
                        "args": ["--pack", str(files["pack"]), "--native", str(files["trunk"]),
                                 "--ple-gguf", str(files["table"])]}
            (folder / "good.json").write_text(json.dumps(settings))
            (folder / "broken.json").write_text("{")
            with mock.patch.object(strata, "MODELS", folder), mock.patch.object(strata, "_PROGRAM", folder):
                self.assertEqual(strata.settings_for(files["model.gguf"]), settings)
                self.assertIsNone(strata.settings_for(folder / "other.gguf"))
                files["trunk"].unlink()
                self.assertIsNone(strata.settings_for(files["model.gguf"]))

    def test_chat_sends_no_more_stop_words_than_strata_accepts(self):
        with mock.patch.dict(sys.modules, {"llama_cpp": mock.MagicMock()}):
            import engine
        self.assertLessEqual(len(engine._stream_stops("qwen")), 4)


class Thinking(unittest.TestCase):
    """What Juno does when the model uses up its thinking room."""

    def answer(self, *replies, question="Hi"):
        import engine
        from llama_server import LlamaServer

        llm = LlamaServer.__new__(LlamaServer)
        llm.context_size, asked = 32768, []

        def create(**body):
            asked.append(body)
            for kind, text in replies[len(asked) - 1]:
                yield {"choices": [{"delta": {kind: text}}]}
            yield {"choices": [{"delta": {}, "finish_reason": "stop"}]}

        llm.create_chat_completion = create
        before, engine._llm = engine._llm, llm
        try:
            out = list(engine._stream_text([{"role": "user", "content": question}], 500, 0.6, "qwen", question, True))
        finally:
            engine._llm = before
        return asked, "".join(t for t in out if not t.startswith(engine.THINKING))

    def test_a_finished_thought_is_left_alone(self):
        asked, text = self.answer([("reasoning_content", "easy"), ("content", "Four.")])
        self.assertEqual((len(asked), text), (1, "Four."))

    def test_a_cut_thought_is_sorted_and_admitted(self):
        asked, text = self.answer(
            [("reasoning_content", "1 is 29. 2 is hmm\n\nI have thought about this"), ("reasoning_content", " long enough; time"),
             ("content", "2 is 1994")],
            [("reasoning_content", "Settled: 1"), ("content", "1. 29"), ("content", "\n2. Not finished.")])
        self.assertEqual(len(asked), 2)
        last = asked[1]["messages"][-1]
        self.assertTrue(asked[1]["continue_final_message"])
        self.assertTrue(last["reasoning_content"].startswith("1 is 29. 2 is hmm\n\nI'm out of thinking time"))
        self.assertNotIn("1994", text)
        self.assertTrue(text.startswith("1. 29\n2. Not finished."))
        self.assertIn("ran out of thinking time", text)

    def test_long_chats_leave_room_to_answer(self):
        import engine

        def budget(letters):
            return engine._thinking_budget([{"role": "user", "content": "x" * letters}], 32768)
        self.assertEqual(budget(300), 20000)
        self.assertEqual(budget(45000), 32768 - 15000 - 5000)
        self.assertEqual(budget(200000), 1000)


if __name__ == "__main__":
    unittest.main()
