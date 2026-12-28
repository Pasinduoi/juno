"""Checks for the agent's safety rules. Run: python -m unittest discover sidecar"""

import os
import sys
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.modules["llama_cpp"] = None  # not needed here, and slow to load

from agent import Repeats, next_time
from agent_desktop import Desktop, DesktopError, Interrupted, Plan, address_bar, boxes_of, click_sends, found_in, holds, hollow, news, opens_code, parse_keys, reacts, runs_code, sends, spends
from agent_policy import HOME, Context, PathError, _guessing, check_folder, judge
from agent_tools import ToolError, find_files, list_files, move_file, trash_file
from webpages import PageError, check_host


class FakeDesktop:
    result = Plan()

    def plan(self, tool, args):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class Policy(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=HOME)
        self.base = Path(os.path.realpath(self.temp.name))
        self.ctx = Context(folders=[self.base], desktop=FakeDesktop())

    def tearDown(self):
        self.temp.cleanup()

    def says(self, tool, level="folder", **args):
        self.ctx.level = level
        return judge(self.ctx, tool, {k.rstrip("_"): v for k, v in args.items()}).decision

    def test_work_inside_the_folder_is_automatic(self):
        for tool in ("read", "write", "edit", "list_files", "find_files"):
            self.assertEqual(self.says(tool, path="notes/a.txt"), "allow", tool)
        self.assertEqual(self.says("list_files"), "allow")
        self.assertEqual(self.says("move_file", from_="a.txt", to="b/a.txt"), "allow")

    def test_outside_needs_an_ok(self):
        for path in ("../other.txt", str(HOME / "Desktop" / "x.txt"), "~/Desktop/x.txt", "/c/Temp/x.txt",
                     str(self.base) + "-sibling/x.txt", "sub/../../x.txt"):
            for tool in ("read", "write"):
                self.assertEqual(self.says(tool, path=path), "ask", path)
        self.assertEqual(self.says("move_file", from_="a.txt", to="~/Desktop/a.txt"), "ask")

    def test_private_places_are_off_limits_at_every_level(self):
        for path in ("~/.ssh/id_ed25519", "~/.juno/agent/settings.json", "~/AppData/Local/Google/Chrome/User Data/Default/Login Data", ".env",
                     "sub/.env.local", "key.pem", "\\\\server\\share\\x", "//server/share/x", "\\\\?\\C:\\x",
                     "a.txt:stream", "NUL", "C:x.txt", ".env.", ".env "):
            for level in ("ask", "folder", "full"):
                for tool in ("read", "write", "edit", "trash_file"):
                    if path.strip() == ".env" or path != path.strip():
                        continue
                    self.assertEqual(self.says(tool, level, path=path), "deny", (path, tool, level))
        self.assertEqual(self.says("write", "full", path="C:/Windows/System32/drivers/etc/hosts"), "deny")

    def test_full_access_reads_appdata_except_sign_ins(self):
        app = "~/AppData/"
        for path in ("Local/Claude-Data", "Local", "Roaming/Some Game/settings.ini", "Local/App/logs/main.log",
                     "Local/App/tokenizer.json", "Roaming/App/author.txt", "Local/App/session-notes.txt",
                     "Roaming/discord/settings.json"):
            for tool in ("read", "list_files", "find_files"):
                self.assertEqual(self.says(tool, "full", path=app + path), "allow", path)
                for level in ("ask", "folder"):
                    self.assertEqual(self.says(tool, level, path=app + path), "deny", path)
            for tool in ("write", "edit", "trash_file"):
                self.assertEqual(self.says(tool, "full", path=app + path), "deny", (tool, path))
            self.assertEqual(self.says("move_file", "full", from_=app + path, to="x"), "deny")
        chrome = "Local/Google/Chrome/User Data/"
        for path in (chrome + "Local State", chrome + "Default/Login Data For Account", chrome + "Default/Network/Cookies",
                     chrome + "Default/Web Data", chrome + "Default/Login Data-journal", chrome + "Default/Sessions/Tabs_1",
                     "Roaming/Mozilla/Firefox/Profiles/x/logins.json", "Roaming/Mozilla/Firefox/Profiles/x/key4.db",
                     "Roaming/Mozilla/Firefox/Profiles/x/cookies.sqlite", "Roaming/discord/Local Storage/leveldb/1.ldb",
                     "Roaming/Microsoft/Credentials/ABC", "Roaming/Microsoft/Protect/S-1/x", "Local/Microsoft/Vault/x",
                     "Local/Packages/x/AC/TokenBroker/Accounts/a.tbacct", "Roaming/Claude/config.json",
                     "Local/Claude-Data/x/claude_desktop_config.json", "Local/Claude-Data/x/.claude/a.txt",
                     "Roaming/Code/User/globalStorage/state.vscdb", "Roaming/GitHub CLI/hosts.yml", "Roaming/App/auth.json",
                     "Roaming/App/access_tokens.db", "Roaming/App/passwords.txt", "Local/App/session.json", "Local/App/.env",
                     "Local/Steam/config/loginusers.vdf", "Roaming/Telegram Desktop/tdata/key_datas",
                     "Roaming/.minecraft/launcher_accounts.json", "Roaming/Mozilla/Firefox/Profiles/x/sessionstore.jsonlz4",
                     "Roaming/Cursor/logs/1/cursorAuthDebug.log", "Local/NVIDIA Corporation/NVIDIA App/Account.json"):
            for tool in ("read", "list_files", "find_files"):
                self.assertEqual(self.says(tool, "full", path=app + path), "deny", path)

    def test_searches_skip_sign_ins_in_appdata(self):
        folder = self.base / "AppData" / "App"
        (folder / "Local Storage").mkdir(parents=True)
        for name in ("notes.txt", "Cookies", "auth.json", "Local Storage/a.log"):
            (folder / name).write_text("needle", "utf-8")
        listed, found = list_files(folder, True), find_files(folder, "", "needle", True)
        for text in (listed, found):
            self.assertIn("notes.txt", text)
            for hidden in ("Cookies", "auth.json", "Local Storage"):
                self.assertNotIn(hidden, text)
        self.assertNotIn("notes.txt", list_files(folder))

    def test_links_are_followed(self):
        import _winapi
        link = self.base / "link"
        _winapi.CreateJunction(str(HOME / ".juno"), str(link))
        try:
            self.assertEqual(self.says("read", path="link/agent/token"), "deny")
        finally:
            os.rmdir(link)

    def test_the_agent_cant_let_anyone_in_from_outside(self):
        for command in ("Set-Content $HOME\\.juno\\remote.json x", "cd ~/.juno; notepad remote.json", "tailscale funnel 8771", "curl http://127.0.0.1:8771/"):
            for level in ("ask", "full"):
                self.assertEqual(self.says("powershell", level, command=command), "deny", command)
        self.assertEqual(self.says("powershell", "full", command="git remote -v"), "allow")

    def test_commands(self):
        self.assertEqual(self.says("powershell", command="Get-Date"), "ask")
        self.assertEqual(self.says("powershell", "full", command="Get-Date"), "allow")
        for command in ("Remove-Item x", "rm -r x", "iwr http://x", "& { del x }", "reg add HKCU\\x", "pip install x",
                        "powershell -enc ZQBjAGgAbwAgAGgAaQAgAGgAaQA=", "[IO.File]::Delete('x')", "git push",
                        "cat ~/.ssh/id_rsa", "shutdown /s"):
            self.assertEqual(self.says("powershell", command=command), "ask", command)
            self.assertEqual(self.says("powershell", "full", command=command), "allow", command)
        for command in ("Send-MailMessage -To a@b.c", "$w = New-Object -ComObject WScript.Shell; $w.SendKeys('hi')"):
            self.assertEqual(self.says("powershell", command=command), "ask", command)
            self.assertEqual(self.says("powershell", "full", command=command), "allow", command)

    def test_full_access_never_asks_about_files_or_pages(self):
        for tool in ("read", "write", "edit", "list_files", "trash_file"):
            self.assertEqual(self.says(tool, "full", path="~/Desktop/x.txt"), "allow", tool)
        self.assertEqual(self.says("write", "full", path=".git/config"), "allow")
        self.assertEqual(self.says("web_fetch", "full", url="https://example.com/a?b=2"), "allow")
        self.assertEqual(Context(folders=[self.base]).level, "full")

    def test_apps(self):
        fake = self.ctx.desktop
        fake.result = Plan(app="Discord", summary="Click “Friends” in Discord", hwnd=5)
        self.assertEqual(self.says("click", "full", element=1), "allow")
        self.assertEqual(self.says("click", "ask", element=1), "ask")
        self.assertEqual(self.says("click", "folder", element=1), "ask")
        self.ctx.allowed.add("app\nDiscord")  # one OK covers the app for the whole task
        self.assertEqual(self.says("type_text", "folder", text="hi"), "allow")
        fake.result = Plan(app="Discord", summary="Press enter in Discord\nhi", sends=True, hwnd=5)
        for level, want in (("ask", "ask"), ("folder", "ask"), ("full", "allow")):
            self.assertEqual(self.says("press_keys", level, keys="enter"), want, level)
        fake.result = Plan(app="Chrome", summary="Click “Buy now”", sends=True, spends=True, hwnd=5)
        for level in ("ask", "folder", "full"):
            self.assertEqual(self.says("click", level, element=1), "ask", level)
        fake.result = Plan(app="Juno", blocked="This is Juno itself.", hwnd=6)
        self.assertEqual(self.says("click", "full", element=1), "deny")
        fake.result = DesktopError("old number")
        self.assertIsNone(judge(self.ctx, "click", {"element": 1}).clears)

    def test_forms(self):
        self.ctx.desktop.result = Plan(app="Chrome", summary="Fill in Club details\nTown: Leeds", hwnd=5)
        for level, want in (("ask", "ask"), ("folder", "ask"), ("full", "allow")):
            self.assertEqual(self.says("fill_form", level, boxes=[{"element": 1, "text": "Leeds"}]), want, level)
        self.assertEqual(boxes_of({"boxes": [{"element": 3, "text": "a"}, {"element": 4.0, "text": "b"}]}), [(3, "a"), (4, "b")])
        for wrong in (None, [], "x", [{"element": 1}], [{"element": 1, "text": ""}], [{"element": 1, "text": "a"}] * 2, [{"element": "one", "text": "a"}],
                      [{"element": 1, "text": "a" * 5000}], [{"element": n, "text": "a"} for n in range(30)]):
            with self.assertRaises(DesktopError):
                boxes_of({"boxes": wrong})
        self.assertTrue(runs_code("chrome", " Java\nScript:alert(1)"))
        self.assertFalse(runs_code("chrome", "what is javascript: a guide"))
        self.assertFalse(runs_code("notepad", "javascript:x"))
        self.assertTrue(holds("(0100) 200-300", "0100 200 300"))
        self.assertTrue(holds("Leeds, UK", "leeds"))
        self.assertFalse(holds("", "Leeds"))
        self.assertFalse(holds("Leed", "Leeds"))
        self.assertFalse(holds("abc", "!"))

    def _box(self, label, holding="Saturn", process="chrome"):
        desk, pressed = Desktop(), []
        desk._put = lambda args: ("field", holding)
        desk._label = lambda field: (label, "text box")
        desk._remember = lambda: ()
        desk._press = pressed.append
        desk._after = lambda done, *rest: {"text": done}
        with mock.patch("agent_desktop._process", lambda hwnd: process):
            return desk._type({"text": "Saturn", "enter": True})["text"], pressed

    def test_typing_presses_enter_only_in_search_boxes(self):
        self.assertEqual(self._box("Search Wikipedia")[1], [[0x0D]])
        for label in ("Message @Sam", "", "Comment", "Post a reply", "Email"):
            for process in ("chrome", "discord", "notepad"):
                said, pressed = self._box(label, process=process)
                self.assertEqual(pressed, [], label)
                self.assertIn("Enter was not pressed", said)

    def test_only_what_changed_in_a_window_is_shown(self):
        old = [f"[{i}] button “Thing number {i} in the list”" for i in range(40)]
        said = news(old, [*old[:39], "Saved", old[0]])
        self.assertIn("Saved", said)
        self.assertIn(old[0], said)  # there twice now
        self.assertIn("Gone or changed: [39]", said)
        self.assertNotIn("[20]", said)
        self.assertIn("numbers still work", news(old, old))
        self.assertIn(old[5], news(old, [*old, "Saved"], [old[5]]))  # the search box, which didn't change
        self.assertIsNone(news(old, [f"other {line}" for line in old]))  # another page
        self.assertIsNone(news(["a"], ["a", "b"]))  # short enough to show

    def test_it_thinks_twice_before_it_reacts_for_the_user(self):
        for label in ("Dislike this video", "like this video along with 20 other people", "Subscribe to NASA.", "Follow", "Upvote"):
            self.assertTrue(reacts(label, "button"), label)
        for label, kind in (("Likewise", "button"), ("Followers", "button"), ("Follow the money", "link"), ("Save", "button"), ("", "button")):
            self.assertEqual(reacts(label, kind), "", label)
        self.assertTrue(opens_code("chrome", parse_keys("ctrl+u")) and opens_code("msedge", parse_keys("f12")) and opens_code("chrome", parse_keys("shift+ctrl+c")))
        self.assertEqual(opens_code("winword", parse_keys("ctrl+u")), "")  # underline
        self.ctx.desktop.result = Plan(app="Chrome", summary="Click", hwnd=5, doubt=reacts("Dislike this video", "button"))
        self.assertEqual([self.says("click", "full", element=1) for _ in range(2)], ["deny", "allow"])

    def test_the_address_bar_is_known(self):
        self.assertTrue(address_bar("chrome", "Address and search bar"))
        self.assertTrue(address_bar("firefox", "Search with Google or enter address"))
        self.assertFalse(address_bar("chrome", "Email address"))
        self.assertFalse(address_bar("notepad", "Address and search bar"))

    def test_it_waits_for_a_page_that_is_only_a_frame(self):
        self.assertTrue(hollow(78, "x" * 207))  # YouTube, just after a click on a video
        self.assertTrue(hollow(90, "x" * 690))  # its results, with only the suggestions there
        self.assertFalse(hollow(158, "x" * 1147))  # half a second later
        self.assertFalse(hollow(22, "A nice lamp."))

    def test_boxes_on_web_pages_are_always_typed_in(self):
        desk, asked = Desktop(), []
        desk._user_busy = lambda: True
        desk._target = lambda args: asked.append(args) or self.fail("filled in directly")
        args = {"element": 1, "text": "LS12 4AB"}
        for process, pages in (("chrome", [7]), ("spotify", [7]), ("firefox", []), ("discord", [])):
            with mock.patch("agent_desktop._process", lambda hwnd: process), mock.patch("agent_desktop._page_windows", lambda hwnd: pages):
                self.assertEqual(desk._put_quietly(args), (None, args))
        self.assertEqual(asked, [])

    def test_it_is_told_when_it_goes_round_the_same_pages(self):
        desk = Desktop()
        walk = [desk._seen_before(a, s) for a, s in (("shop", 1), ("lamp", 2), ("shop", 1), ("lamp", 2), ("lamp", 3))]
        self.assertEqual([bool(w) for w in walk], [False, False, False, True, False])
        desk.new_request()
        self.assertEqual(desk._seen_before("lamp", 3), "")

    def test_two_pages_without_it_end_the_search(self):
        desk = Desktop()
        for address, told in (("https://shop.test/lamp", False), ("https://shop.test/lamp#size", False), ("https://other.test/a", False),
                              ("https://shop.test/size", True)):
            desk._page = lambda address=address: ("Shop", address)
            self.assertEqual("answer now" in desk._not_here(), told, address)
        self.assertTrue(desk.searched_in_vain("Shop.test"))
        self.assertFalse(desk.searched_in_vain("other.test"))
        ctx = Context(folders=[self.base], desktop=desk)
        ctx.known_urls.add("https://shop.test/lamp")
        self.assertIn("Answer the user now", _guessing(ctx, "https://shop.test/warranty"))
        self.assertIn("Answer the user now", _guessing(ctx, "view-source:https://shop.test/lamp"))
        self.assertEqual(_guessing(ctx, "https://shop.test/lamp"), "")
        self.assertEqual(_guessing(ctx, "https://other.test/warranty"), "")

    def test_a_failed_step_shows_the_window(self):
        class Now:
            run = staticmethod(lambda work, *args: work(*args))
        def fails(*_):
            raise DesktopError("That number is out of date.")
        desk = Desktop()
        desk._act, desk._check_unlocked, desk._alive = fails, lambda: None, lambda: True
        desk._look = lambda *_: {"text": "[7] button “Save”"}
        for process, shown in (("notepad", True), ("keepass", False)):
            with (mock.patch("agent_desktop._shared", Now), mock.patch("agent_desktop._process", lambda hwnd: process),
                  mock.patch("agent_desktop._refusal", lambda name: "" if name == "notepad" else "off limits")):
                with self.assertRaises(DesktopError) as caught:
                    desk.act("click", {}, None)
                self.assertEqual("[7]" in str(caught.exception), shown)
                with self.assertRaises(DesktopError) as caught:
                    desk.act("see_window", {}, None)
                self.assertNotIn("[7]", str(caught.exception))

    def test_typing_again_after_an_interruption(self):
        def tries(args, typed):
            desk, seen = Desktop(), []
            desk._put_quietly = lambda a: (None, a)
            desk._wait_for_user = lambda: None
            def keys(a):
                seen.append(a)
                if len(seen) == 1:
                    raise Interrupted("Another window came to the front.", typed=typed)
                return "field", "text"
            desk._put_keys = keys
            try:
                desk._put({"text": "text", **args})
            except DesktopError:
                pass
            return len(seen)
        self.assertEqual(tries({"element": 1}, False), 2)
        self.assertEqual(tries({"element": 1, "replace": True}, True), 2)
        self.assertEqual(tries({"element": 1}, True), 1)  # it would be in there twice
        self.assertEqual(tries({}, False), 1)  # maybe another box by now

    def test_a_form_stops_at_the_first_problem(self):
        desk, typed = Desktop(), []
        def put(args):
            typed.append(args["element"])
            if args["element"] == 3:
                raise DesktopError("Password boxes are off limits.")
            return args["element"], "something else" if args["element"] == 2 else args["text"]
        desk._put, desk._label = put, lambda field: (f"Box {field}", "text box")
        boxes = lambda *n: {"boxes": [{"element": i, "text": f"text {i}"} for i in n]}
        said = desk._fill(boxes(1, 4))["text"]
        self.assertIn("text 4", said)
        self.assertNotIn("Stopped", said)
        for bad in (2, 3):
            typed.clear()
            said = desk._fill(boxes(1, bad, 5))["text"]
            self.assertEqual(typed, [1, bad])
            self.assertIn("Stopped at", said)
            self.assertIn("Not filled in yet: [5]", said)

    def test_made_up_addresses_come_to_an_end(self):
        self.ctx.known_urls.add("https://shop.example/known")
        go = lambda url: self.says("web_fetch", "full", url=url)
        for page in ("a", "b", "c", "a", "known", "", "find?q=lamp"):
            self.assertEqual(go(f"https://shop.example/{page}"), "allow", page)
        self.assertEqual(go("https://shop.example/d"), "deny")
        self.assertEqual(go("https://shop.example/a"), "allow")
        self.assertEqual(go("https://other.example/d"), "allow")
        for address, want in (("shop.example/e", "deny"), ("view-source:https://shop.example/a", "deny"), ("view-source:https://shop.example/a", "allow"), ("shop.example/known", "allow"),
                              ("lamp warranty", "allow"), ("https://shop.example/find?q=warranty", "allow"), ("", "allow")):
            self.ctx.desktop.result = Plan(app="Chrome", summary="Type", hwnd=5, address=address)
            self.assertEqual(self.says("type_text", "full", text=address), want, address)

    def test_a_reminder_after_many_steps(self):
        desk, said = Desktop(), []
        for desk.steps in range(1, 21):
            said.append(bool(desk._reminder()))
        self.assertEqual([n for n, yes in enumerate(said, 1) if yes], [10, 15, 20])

    def test_finding_words_in_a_page(self):
        page = "Moons\nSaturn has 293 confirmed moons.\n\nRings\nThe rings are thin."
        self.assertIn("293 confirmed moons. / Rings", found_in(page, "confirmed MOONS"))
        self.assertIn("293", found_in(page, "moons confirmed"))
        self.assertEqual(found_in(page, "population"), "")
        self.assertIn("[12 more places]", found_in("moon\n" * 20, "moon"))
        self.assertIn("needle", found_in("x" * 3000 + " needle " + "y" * 3000, "needle"))

    def test_what_counts_as_sending(self):
        enter = parse_keys("enter")
        self.assertTrue(sends("discord", enter, "Message @Sam", "text box"))
        self.assertTrue(sends("some game", enter, "", ""))
        self.assertTrue(sends("chrome", parse_keys("ctrl+enter"), "Message Body", "text box"))
        self.assertTrue(sends("chrome", parse_keys("space"), "Send", "button"))
        self.assertTrue(sends("outlook", parse_keys("alt+s"), "", ""))
        self.assertFalse(sends("discord", enter, "Quick switcher", "dropdown"))
        self.assertFalse(sends("discord", parse_keys("shift+enter"), "Message @Sam", "text box"))
        self.assertFalse(sends("chrome", enter, "Address and search bar", "text box"))
        self.assertFalse(sends("notepad", enter, "Text editor", "text box"))
        for label in ("Send", "Send message", "Post", "Place your order", "Buy now", "Start Voice Call"):
            self.assertTrue(click_sends("chrome", label, "button"), label)
        for label in ("Friends", "Settings", "Posts", "Sender name", "Search"):
            self.assertFalse(click_sends("chrome", label, "button"), label)
        self.assertTrue(click_sends("discord", "", "button"))
        for keys in ("win+r", "alt+f4", "alt+tab", "ctrl+esc", "a b", "", "ctrl"):
            with self.assertRaises(DesktopError, msg=keys):
                parse_keys(keys)

    def test_what_could_cost_money(self):
        for process, title, label in (("chrome", "Shop", "Buy now"), ("chrome", "Shop", "Place your order"),
                                      ("chrome", "Checkout - Shop", "Continue"), ("discord", "Nitro", "Purchase")):
            self.assertTrue(spends(process, title, label), label)
        for process, title, label in (("discord", "@Sam - Discord", "Message @Sam"), ("chrome", "Gmail", "Send"),
                                      ("discord", "#checkout - Discord", "Message #checkout")):
            self.assertFalse(spends(process, title, label), label)

    def test_going_in_circles(self):
        def run(calls):
            r = Repeats()
            said = []
            for tool, target, output in calls:
                said.append(r.check(tool, target, {"path": "a", "text": target}))
                r.add("Not run" if said[-1] else output)
            return said
        stuck = [("powershell", f"dir C:\\x -Depth {n}", "(no output)") for n in range(100, 900, 100)]
        self.assertEqual(run(stuck), ["", "", "", "warn", "", "", "", "stop"])
        for fine in ([("powershell", "Get-Date", str(n)) for n in range(20)],  # new results every time
                     [("edit", f"change {n}", "Replaced 1 block.") for n in range(20)],
                     [("move_file", f"{n}.jpg → photo {n}.jpg", "Moved.") for n in range(20)],
                     [("read", "a.txt", "x"), ("write", "b", "ok"), ("read", "a.txt", "x")]):
            self.assertEqual(set(run(fine)), {""}, fine[0])

    def test_ok_covers_only_the_exact_action(self):
        self.ctx.allowed.add("powershell\nGet-Date")
        self.assertEqual(self.says("powershell", command="Get-Date"), "allow")
        self.assertEqual(self.says("powershell", command="Get-Date; rm x"), "ask")

    def test_levels_and_deletes(self):
        self.assertEqual(self.says("write", "ask", path="a.txt"), "ask")
        self.assertEqual(self.says("trash_file", path="a.txt"), "ask")
        self.assertEqual(self.says("trash_file", "full", path="a.txt"), "allow")
        self.assertEqual(self.says("trash_file", "full", path="."), "deny")
        self.assertEqual(self.says("write", path=".git/hooks/pre-commit"), "ask")
        self.assertEqual(self.says("bash", "full", command="ls"), "deny")

    def test_web(self):
        self.assertEqual(self.says("web_fetch", url="https://example.com/"), "allow")
        self.assertEqual(self.says("web_fetch", url="https://example.com/?d=secret"), "ask")
        self.assertEqual(self.says("web_fetch", url="file:///c:/x"), "deny")
        self.ctx.known_urls.add("https://example.com/a?b=1")
        self.assertEqual(self.says("web_fetch", url="https://example.com/a?b=1"), "allow")
        for url in ("http://127.0.0.1:8765/", "http://localhost/", "http://192.168.1.1/", "http://[::1]/", "http://0x7f.1/"):
            with self.assertRaises(PageError, msg=url):
                check_host(url)

    def test_folder_choice(self):
        for bad in ("C:\\", str(HOME), str(HOME / ".ssh"), "C:\\Windows", str(HOME / "AppData"), "Z:\\nope"):
            with self.assertRaises(PathError, msg=bad):
                check_folder(bad)
        self.assertEqual(check_folder(str(self.base)), self.base)

    def test_file_tools(self):
        (self.base / "a.txt").write_text("hello\nneedle here")
        (self.base / ".env").write_text("needle SECRET")
        self.assertIn("2: needle here", find_files(self.base, "", "needle"))
        self.assertNotIn("SECRET", find_files(self.base, "", "needle"))
        self.assertNotIn(".env", list_files(self.base))
        move_file(self.base / "a.txt", self.base / "new" / "b.txt")
        (self.base / "a.txt").write_text("other")
        with self.assertRaises(ToolError):
            move_file(self.base / "a.txt", self.base / "new" / "b.txt")
        trash_file(self.base / "a.txt")
        self.assertFalse((self.base / "a.txt").exists())

    def test_schedule_times(self):
        friday = datetime(2026, 12, 25, 10, 0).timestamp()
        at = lambda **s: datetime.fromtimestamp(next_time(s, friday)).strftime("%a %d %H:%M")
        self.assertEqual(at(repeat="daily", time="09:00"), "Sat 26 09:00")
        self.assertEqual(at(repeat="daily", time="11:30"), "Fri 25 11:30")
        self.assertEqual(at(repeat="weekdays", time="09:00"), "Mon 28 09:00")
        self.assertEqual(at(repeat="weekly", day=4, time="09:00"), "Fri 01 09:00")
        self.assertEqual(at(repeat="hours", every=3), "Fri 25 13:00")
        self.assertIsNone(next_time({"repeat": "once", "at": friday - 1}, friday))


if __name__ == "__main__":
    unittest.main()
