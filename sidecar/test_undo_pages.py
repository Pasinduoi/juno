"""Checks for Undo, reading long pages and PDFs, and what the chat gets to see.
Run: .venv\\Scripts\\python.exe sidecar\\test_undo_pages.py"""

import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.modules["llama_cpp"] = None

import chat_extras
import undo
import webpages
from agent_policy import HOME
from agent_tools import move_file, trash_file
from memory import Memory
from webpages import Page, PageError, passages, pdf_pages, show


def make_pdf(*pages: str) -> bytes:
    """A small real PDF with one line of text on each page."""
    kids = " ".join(f"{4 + i * 2} 0 R" for i in range(len(pages)))
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 50 700 Td ({text}) Tj ET" if text else ""
        objects += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {5 + i * 2} 0 R >>",
                    f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"]
    out, places = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        places.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode()
    table = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{p:010d} 00000 n \n".encode() for p in places)
    return out + f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{table}\n%%EOF".encode()


class UndoTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=HOME)
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.copies = self.dir / "copies" / "run1"
        self.changed = []
        self.a = self.dir / "a.txt"

    def write(self, path, text):
        undo.before_write(self.changed, path, self.copies)
        path.write_text(text, "utf-8")

    def move(self, a, b):
        move_file(a, b)
        undo.moved(self.changed, a, b)

    def back(self, force=False):
        return undo.undo(self.changed, self.copies, force)

    def test_edits_and_new_files(self):
        self.a.write_text("mine", "utf-8")
        new = self.dir / "new.txt"
        self.write(self.a, "1")
        self.write(self.a, "2")
        self.write(new, "x")
        self.assertEqual(len(self.changed), 2)
        undo.finished(self.changed)
        self.assertEqual(self.back(), (2, 0))
        self.assertEqual(self.a.read_text("utf-8"), "mine")
        self.assertFalse(new.exists())
        # What was replaced is still there.
        self.assertEqual(sorted(Path(c["replaced"]).read_text("utf-8") for c in self.changed), ["2", "x"])
        self.assertEqual(self.back(), (0, 0))

    def test_later_changes_by_the_user_are_left_alone(self):
        self.a.write_text("mine", "utf-8")
        self.write(self.a, "agent")
        undo.finished(self.changed)
        self.a.write_text("mine again", "utf-8")
        self.assertEqual(self.back(), (0, 1))
        self.assertEqual(self.changed[0]["left"], undo.CHANGED)
        self.assertEqual(self.a.read_text("utf-8"), "mine again")
        self.assertEqual(self.back(force=True), (1, 0))
        self.assertEqual(self.a.read_text("utf-8"), "mine")
        self.assertEqual(Path(self.changed[0]["replaced"]).read_text("utf-8"), "mine again")

    def test_user_edit_between_two_rounds(self):
        self.write(self.a, "agent 1")
        undo.finished(self.changed)
        self.a.write_text("user", "utf-8")
        self.write(self.a, "agent 2")
        undo.finished(self.changed)
        self.assertEqual(self.back(), (1, 1))
        self.assertEqual(self.a.read_text("utf-8"), "user")

    def test_moves_and_edits_go_back_in_order(self):
        self.a.write_text("mine", "utf-8")
        b = self.dir / "sub" / "b.txt"
        self.write(self.a, "edited")
        self.move(self.a, b)
        self.write(self.a, "another file")
        self.write(b, "edited more")
        undo.finished(self.changed)
        self.assertEqual(self.back(), (4, 0), self.changed)
        self.assertEqual(self.a.read_text("utf-8"), "mine")
        self.assertFalse(b.exists())

    def test_a_taken_place_is_not_overwritten(self):
        self.a.write_text("mine", "utf-8")
        b = self.dir / "b.txt"
        self.move(self.a, b)
        self.a.write_text("newer", "utf-8")
        self.assertEqual(self.back(force=True), (0, 1))
        self.assertEqual((self.a.read_text("utf-8"), b.read_text("utf-8")), ("newer", "mine"))

    def test_recycle_bin(self):
        self.a.write_text("mine", "utf-8")
        folder = self.dir / "folder"
        folder.mkdir()
        (folder / "c.txt").write_text("c", "utf-8")
        for path in (self.a, folder):
            trash_file(path)
            undo.trashed(self.changed, path)
        self.assertFalse(self.a.exists() or folder.exists())
        self.assertEqual(self.back(), (2, 0), self.changed)
        self.assertEqual(self.a.read_text("utf-8"), "mine")
        self.assertEqual((folder / "c.txt").read_text("utf-8"), "c")

    def test_copies_outlive_a_deleted_task(self):
        self.a.write_text("mine", "utf-8")
        self.write(self.a, "agent")
        undo.finished(self.changed)
        root = self.copies.parent
        undo.keep(self.copies, {"id": "run1", "task": "Tidy", "changed": self.changed})
        item = undo.kept(root)["run1"]
        self.assertEqual(undo.undo(item["changed"], self.copies), (1, 0))
        self.assertEqual(self.a.read_text("utf-8"), "mine")
        undo.save_kept(self.copies, item)
        self.assertEqual(undo.kept(root), {})  # nothing left to undo, but the copies stay
        self.assertTrue(self.copies.exists())
        undo.save_kept(self.copies, {**item, "deleted": time.time() - 31 * 86400})
        undo.kept(root)
        self.assertFalse(self.copies.exists())

    def test_manager_deletes_and_undoes(self):
        import agent
        agent.RUNS, agent.SESSIONS, agent.BACKUPS, agent.DATA = (self.dir / n for n in ("runs", "sessions", "copies", "data"))
        manager = agent.Manager()
        manager.memory = Memory(self.dir / "memory")
        data = {**manager._new("Tidy up", [str(self.dir)], "ask"), "id": "run1", "status": "done"}
        run = manager.runs["run1"] = agent.Run(manager, data)
        self.a.write_text("mine", "utf-8")
        run._keep_original(self.a)
        self.a.write_text("agent", "utf-8")
        undo.finished(data["changed"])
        self.assertEqual(manager.undo("run1"), {"done": 1, "left": 0})
        self.assertEqual(self.a.read_text("utf-8"), "mine")
        run._keep_original(self.a)  # a second round
        self.a.write_text("agent again", "utf-8")
        undo.finished(data["changed"])
        data["status"] = "running"
        with self.assertRaises(ValueError):
            manager.undo("run1")
        data["status"] = "done"
        manager.delete("run1")
        self.assertEqual([(k["id"], k["files"]) for k in manager.state()["kept"]], [("run1", 1)])
        self.assertEqual(manager.undo("run1"), {"done": 1, "left": 0})
        self.assertEqual(self.a.read_text("utf-8"), "mine")
        self.assertEqual(manager.state()["kept"], [])


class PagesTest(unittest.TestCase):
    def setUp(self):
        filler = "\n".join(f"Paragraph {i} is about gardens, birds and the weather in general." for i in range(900))
        self.text = filler + "\nThe warranty for the pump lasts 27 months from delivery.\n" + filler
        self.page = Page("https://example.com/a", "Pumps", self.text, [("https://example.com/w", "Warranty terms"), ("https://example.com/x", "Shop")])

    def test_parts_hold_everything(self):
        parts = self.page.parts()
        self.assertEqual("".join(parts), self.text)
        self.assertTrue(all(0 < len(p) <= webpages.PART for p in parts))
        first, links = show(self.page)
        self.assertIn(f"Part 1 of {len(parts)}", first)
        self.assertEqual(len(links), 2)
        self.assertIn("This is the end", show(self.page, part=99)[0])
        short = show(Page("https://example.com", "T", "Hello there"))[0]
        self.assertNotIn("Part", short)
        self.assertIn("Hello there", short)

    def test_find(self):
        for asked in ("warranty", "how long is the pump's warranty?", "warranties pump"):
            text, links = show(self.page, asked)
            self.assertIn("27 months", text, asked)
            self.assertLess(len(text), webpages.PART + 1500)
        self.assertEqual(links, ["https://example.com/w"])
        self.assertIn("Nothing on this page", show(self.page, "submarine")[0])
        self.assertIn("Nothing on this page", show(self.page, "?!")[0])

    def test_passages_stay_in_their_room(self):
        for room in (400, 2000, 6000):
            self.assertLessEqual(sum(len(t) for _, t in passages(self.text, "gardens warranty", room)), room)
        self.assertEqual(passages("", "x", 500), [])
        self.assertEqual(passages("short text about cats", "cat", 500)[0][1], "short text about cats")

    def test_table_rows_stay_together(self):
        page = webpages._PageText("https://example.com")
        page.feed("<table><tr><th>Item<th>Price</tr><tr><td>Tea</td><td>3.50</td></tr></table><script>x</script>")
        self.assertIn("| Tea | 3.50", webpages.tidy("".join(page.parts)))

    def test_pdf(self):
        pages = pdf_pages(make_pdf("The first page", "", "Total due 512 pounds"))
        self.assertEqual(pages, ["The first page", "", "Total due 512 pounds"])
        self.assertEqual(webpages.number_pages(pages), "[Page 1]\nThe first page\n[Page 3]\nTotal due 512 pounds")
        for bad in (b"", b"hello", b"%PDF-1.4 broken", make_pdf("")):
            with self.assertRaises(PageError):
                pdf_pages(bad)


class ChatTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        chat_extras.FILES = Path(temp.name) / "files"
        self.memory = Memory(Path(temp.name) / "memory")

    def ask(self, *messages):
        messages = [{"role": "user", "content": m, "files": []} if isinstance(m, str) else m for m in messages]
        system, question = chat_extras.prepare(messages, "Be good.", self.memory)
        return system, question, messages

    def test_nothing_remembered_changes_nothing(self):
        system, question, messages = self.ask("[Monday 1 January 2026, 10:00]\nHello")
        self.assertEqual((system, question), ("Be good.", "Hello"))
        self.assertEqual(messages, [{"role": "user", "content": "[Monday 1 January 2026, 10:00]\nHello"}])

    def test_memories(self):
        self.memory.remember("Likes short answers", "Answers", "", always=True)
        self.memory.remember("The user takes coffee with oat milk", "Coffee", "coffee, latte")
        self.memory.remember("1. Open Outlook\n2. Press ctrl+n", "Coffee order by mail", "coffee order", kind="skills")
        system, _, messages = self.ask("What about coffee?", {"role": "assistant", "content": "Yes"}, "And coffee again?")
        self.assertIn("Likes short answers", system)
        self.assertNotIn("Outlook", system + messages[0]["content"])
        self.assertIn("oat milk", messages[0]["content"])
        self.assertEqual(messages[2]["content"], "And coffee again?")  # once is enough
        self.assertEqual(self.ask("What about coffee?")[2][0], messages[0])  # the same words every time

    def test_short_pdf_goes_in_whole(self):
        held = chat_extras.add_pdf("Invoice.pdf", make_pdf("Coffee machine", "Total due 512 pounds"))
        self.assertEqual((held["name"], held["pages"]), ("Invoice.pdf", 2))
        self.memory.remember("The user takes coffee with oat milk", "Coffee", "coffee")
        first = {"role": "user", "content": [{"type": "image_url"}, {"type": "text", "text": "How much?"}], "files": [held["id"]]}
        _, _, messages = self.ask(first, {"role": "assistant", "content": "512"}, "Sure?")
        text = messages[0]["content"][1]["text"]
        self.assertIn("[Page 2]\nTotal due 512 pounds", text)
        self.assertTrue(text.endswith("How much?"))
        self.assertNotIn("oat milk", text)  # words in a PDF never bring up a memory
        self.assertNotIn("files", messages[0])
        chat_extras.remove_file(held["id"])
        self.assertIn("no longer on this PC", self.ask({"role": "user", "content": "x", "files": [held["id"]]})[2][0]["content"])
        for bad in ("../../x", "", "abc"):
            with self.assertRaises(KeyError):
                chat_extras.remove_file(bad)

    def test_long_pdf_gives_what_fits_the_question(self):
        pages = [f"Chapter {i}. " + "Rain fell on the old town and nobody minded much. " * 40 for i in range(1, 80)]
        pages[56] += "The deposit is returned within 19 days."
        old, chat_extras.pdf_pages = chat_extras.pdf_pages, lambda data: pages
        self.addCleanup(setattr, chat_extras, "pdf_pages", old)
        held = chat_extras.add_pdf("Lease.pdf", b"")
        _, _, messages = self.ask({"role": "user", "content": "Read this", "files": [held["id"]]}, {"role": "assistant", "content": "ok"},
                                  "When do I get the deposit back?")
        self.assertLess(len(messages[0]["content"]), 200)
        self.assertIn("within 19 days", messages[2]["content"])
        self.assertIn("[Page 57]", messages[2]["content"])
        self.assertLess(len(messages[2]["content"]), chat_extras.ROOM)
        _, _, messages = self.ask({"role": "user", "content": "What is on page 70?", "files": [held["id"]]})
        self.assertIn("[Page 70]\nChapter 70.", messages[0]["content"])
        for asked in ("Summarise this", ""):
            text = self.ask({"role": "user", "content": asked, "files": [held["id"]]})[2][0]["content"]
            self.assertTrue(all(any(f"Chapter {n}." in text for n in range(at, at + 5)) for at in (2, 20, 40, 60, 74)), asked)
            self.assertLess(len(text), chat_extras.ROOM)

    def test_search_reads_the_pages(self):
        import search
        page = Page("https://a.example/x", "Pump facts", "Intro. " * 900 + "\nThe warranty lasts 27 months.\n" + "Outro. " * 900)

        def read(url, seconds):
            if "slow" in url:
                time.sleep(3)
            if "bad" in url:
                raise PageError("no")
            return page
        olds = search._find, search.read_page, search._READ_SECONDS
        self.addCleanup(lambda: [setattr(search, n, v) for n, v in zip(("_find", "read_page", "_READ_SECONDS"), olds)])
        search._find = lambda q, n: [{"title": t, "body": "snippet", "href": f"https://{t}.example/x"} for t in ("slow", "bad", "a")]
        search.read_page, search._READ_SECONDS = read, 1
        began = time.monotonic()
        text = search.search_and_read("pump warranty")
        self.assertLess(time.monotonic() - began, 2)
        self.assertIn("27 months", text)
        self.assertIn("snippet", text)
        self.assertLess(len(text), 6000)
        search._find = lambda q, n: 1 / 0
        self.assertIn("failed", search.search_and_read("x"))


if __name__ == "__main__":
    unittest.main()
