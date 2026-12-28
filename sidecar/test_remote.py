"""Tries to get into Juno's page from outside, and checks that only a paired device of the owner can."""

import hashlib
import json
import os
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.modules["llama_cpp"] = None
os.environ["JUNO_TOKEN"] = "x"

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from webauthn.helpers import bytes_to_base64url as b64

import remote as r
import voice_api
from agent import manager
from voice_talk import Talk

HOST = "pc.example.ts.net"
AT = f"https://{HOST}:{r.OUTSIDE}"
GOOD = {"host": f"{HOST}:{r.OUTSIDE}", "tailscale-user-login": "Me@example.com", "origin": AT}


class Phone:
    """A passkey, as a phone holds it."""

    def __init__(self):
        self.key, self.id, self.count = ec.generate_private_key(ec.SECP256R1()), os.urandom(16), 0

    def _data(self, kind, challenge, origin, more=b"", flags=0x05):
        self.count += 1
        client = json.dumps({"type": kind, "challenge": challenge, "origin": origin, "crossOrigin": False}).encode()
        return client, hashlib.sha256(HOST.encode()).digest() + bytes([flags | (0x40 if more else 0)]) + struct.pack(">I", self.count) + more

    def make(self, options, origin=AT, flags=0x05):
        n = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})
        client, data = self._data("webauthn.create", options["challenge"], origin, bytes(16) + struct.pack(">H", 16) + self.id + cose, flags)
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key", "clientExtensionResults": {}, "response": {
            "clientDataJSON": b64(client), "attestationObject": b64(cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data}))}}

    def sign(self, options, origin=AT, flags=0x05):
        client, data = self._data("webauthn.get", options["challenge"], origin, flags=flags)
        signed = self.key.sign(data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key", "clientExtensionResults": {}, "response": {
            "clientDataJSON": b64(client), "authenticatorData": b64(data), "signature": b64(signed), "userHandle": None}}


class Away(unittest.TestCase):
    def setUp(self):
        voice_api.voice._start = mock.Mock(side_effect=AssertionError("tests never start the voice program"))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patch in (mock.patch.object(r, "FILE", Path(folder.name) / "remote.json"), mock.patch.object(r, "tailscale", side_effect=AssertionError("not in a test"))):
            patch.start()
            self.addCleanup(patch.stop)
        r.remote.__init__()
        r.remote.data = {"on": True, "screen": False, "devices": [], "log": []}
        r.remote.network.name, r.remote.network.owner = HOST, "me@example.com"
        r.remote._server = mock.Mock()
        self.web = TestClient(r.site, base_url=AT)
        self.phone = Phone()

    def post(self, path, body, **headers):
        return self.web.post(path, json=body, headers={**GOOD, **headers})

    def pair(self, phone=None, **how):
        asked = self.post("/api/pair", {"code": r.remote.new_code(), "name": "iPhone"}).json()
        return self.post("/api/paired", {"key": asked["key"], "credential": (phone or self.phone).make(asked["options"], **how)})

    def enter(self, phone=None, **how):
        asked = self.post("/api/sign-in", {}).json()
        return self.post("/api/signed-in", {"key": asked["key"], "credential": (phone or self.phone).sign(asked["options"], **how)})

    def refuses(self, token, headers=GOOD):
        try:
            with self.web.websocket_connect("/api/live", headers=headers) as line:
                line.send_json({"token": token})
                line.receive_json()
        except WebSocketDisconnect as exc:
            return exc.code in (1008, 4401)
        return False

    def test_the_owner_gets_in(self):
        self.assertEqual(self.pair().status_code, 200)
        answer = self.enter()
        self.assertEqual(answer.status_code, 200)
        with self.web.websocket_connect("/api/live", headers=GOOD) as line:
            line.send_json({"token": answer.json()["token"]})
            self.assertEqual(line.receive_json()["event"], "talk")
            self.assertEqual(r.remote.state()["connected"], "iPhone")
        self.assertNotIn(answer.json()["token"], str(vars(r.remote)))  # only its hash is kept

    def test_others_dont_even_see_the_page(self):
        for wrong in ({"tailscale-user-login": "friend@example.com"}, {"tailscale-user-login": ""}, {"tailscale-funnel-request": "?1"},
                      {"host": "evil.example"}, {"host": f"{HOST}"}, {"host": "127.0.0.1:8771"}, {"origin": "https://evil.example"}, {"origin": f"https://{HOST}"}, {"origin": "null"}):
            headers = {**GOOD, **wrong}
            self.assertEqual(self.web.get("/", headers=headers).status_code, 403, wrong)
            self.assertEqual(self.post("/api/sign-in", {}, **wrong).status_code, 403, wrong)
            self.assertTrue(self.refuses("x", headers), wrong)
        no_origin = {k: v for k, v in GOOD.items() if k != "origin"}
        self.assertEqual(self.web.post("/api/sign-in", json={}, headers=no_origin).status_code, 403)
        self.assertTrue(self.refuses("x", no_origin))
        r.remote.data["on"] = False
        self.assertEqual(self.web.get("/", headers=GOOD).status_code, 403)

    def test_a_token_is_needed_and_runs_out(self):
        token = self.pair().json()["token"]
        for wrong in ("", None, 5, "x" * 43, token[:-1]):
            self.assertTrue(self.refuses(wrong), wrong)
        self.assertFalse(self.refuses(token))
        now = time.time()
        with mock.patch.object(r.time, "time", lambda: now + r.AWAY + 5):
            self.assertTrue(self.refuses(token))
        token = self.enter().json()["token"]
        r.remote.lock_out()
        self.assertTrue(self.refuses(token))
        token = self.enter().json()["token"]
        r.remote.forget(b64(self.phone.id))
        self.assertTrue(self.refuses(token))
        self.assertEqual(self.post("/api/sign-in", {}).status_code, 409)

    def test_passkeys_that_dont_count(self):
        self.pair()
        self.assertEqual(self.enter(Phone()).status_code, 403)                  # not paired
        fake = Phone()
        fake.id = self.phone.id
        self.assertEqual(self.enter(fake).status_code, 403)                     # says it is, but can't sign
        self.assertEqual(self.enter(origin=f"https://{HOST}").status_code, 403)  # signed on another site of this PC
        self.assertEqual(self.enter(flags=0x01).status_code, 403)               # no face, finger or PIN
        asked = self.post("/api/sign-in", {}).json()
        signed = {"key": asked["key"], "credential": self.phone.sign(asked["options"])}
        self.assertEqual([self.post("/api/signed-in", signed).status_code for _ in range(2)], [200, 403])  # once only
        other = self.post("/api/sign-in", {}).json()
        self.assertEqual(self.post("/api/signed-in", {"key": other["key"], "credential": signed["credential"]}).status_code, 403)  # an old one

    def test_pairing_needs_the_code_from_the_pc(self):
        self.assertEqual(self.post("/api/pair", {"code": "AAAAAAAA"}).status_code, 403)
        code = r.remote.new_code()
        wrong = "A" * 8 if code != "A" * 8 else "B" * 8
        self.assertEqual({self.post("/api/pair", {"code": wrong}).status_code for _ in range(r.CODE_TRIES)}, {403})
        self.assertEqual(self.post("/api/pair", {"code": code}).status_code, 403)  # used up by the guesses
        self.assertEqual(self.pair(flags=0x01).status_code, 403)
        self.assertEqual(self.pair(origin="https://evil.example").status_code, 403)
        code = r.remote.new_code()
        first, second = (self.post("/api/pair", {"code": code}).json() for _ in range(2))
        self.assertEqual(self.post("/api/paired", {"key": first["key"], "credential": self.phone.make(first["options"])}).status_code, 200)
        self.assertEqual(self.post("/api/paired", {"key": second["key"], "credential": Phone().make(second["options"])}).status_code, 403)
        asked = self.post("/api/sign-in", {}).json()
        self.assertEqual(self.post("/api/paired", {"key": asked["key"], "credential": Phone().make(asked["options"])}).status_code, 403)

    def test_files_and_big_requests(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(r, "PAGE", Path(folder) / "remote"):
            (Path(folder) / "remote").mkdir()
            (Path(folder) / "remote" / "remote.html").write_text("Juno")
            (Path(folder) / "secret.html").write_text("no")
            page = self.web.get("/", headers=GOOD)
            self.assertEqual((page.text, page.headers["cache-control"], page.headers["x-frame-options"]), ("Juno", "no-store", "DENY"))
            for path in ("/../secret.html", "/%2e%2e/secret.html", "/..%5csecret.html", "/C:/Windows/win.ini", "/docs", "/openapi.json", "/agent/state", "/remote"):
                self.assertIn(self.web.get(path, headers=GOOD).status_code, (404, 403), path)
        self.assertEqual(self.post("/api/sign-in", {"x": "y" * 40000}).status_code, 413)

    def test_the_screen_is_only_there_when_it_may_be(self):
        import agent_desktop

        token = self.pair().json()["token"]
        shots = []
        with mock.patch.object(agent_desktop, "monitor_picture", lambda i: shots.append(i) or (2, b"jpg%d" % len(shots))), \
                mock.patch.object(manager, "busy", lambda: self.busy):
            for allowed, self.busy, seen in ((False, True, False), (True, False, False), (True, True, True)):
                shots.clear()
                r.remote.data["screen"] = allowed
                with self.web.websocket_connect("/api/live", headers=GOOD) as line:
                    line.send_json({"token": token})
                    line.send_json({"do": "watch", "monitor": 0})
                    got = None
                    while got is None:
                        m = line.receive()
                        got = m["bytes"][:2] if m.get("bytes") else True if '"why"' in (m.get("text") or "") else None
                self.assertEqual((got == b"\x02\x02", bool(shots)), (seen, seen))

    def test_what_it_shows_of_a_task(self):
        steps = [{"id": "1", "kind": "user", "text": "old"}, {"id": "2", "kind": "tool", "tool": "read", "target": "a.txt", "output": "SECRET", "status": "done"}]
        told = r._told({"id": "r", "status": "waiting", "steps": steps, "approvals": [{"id": "a", "tool": "write", "target": "a", "reason": "b", "detail": "SECRET"}]})
        self.assertNotIn("SECRET", str(told))
        self.assertEqual(len(told["steps"]), 1)

    def test_funnel_can_never_use_its_port(self):
        self.assertNotIn(r.OUTSIDE, (443, 8443, 10000))
        said = []

        def answer(*args):
            said.append(args)
            return json.dumps({"AllowFunnel": {f"{HOST}:{r.OUTSIDE}": True}}) if "status" in args else ""
        with mock.patch.object(r, "tailscale", answer), self.assertRaises(OSError):
            r.remote.network.share(True)
        self.assertEqual(said[-1], ("serve", f"--https={r.OUTSIDE}", "off"))
        self.assertFalse(any("reset" in a or "funnel" in a for a in said))  # what else is shared stays

    def test_the_far_mic_never_opens_the_one_here(self):
        orders = []
        talk = Talk(lambda o, start=True: orders.append(o), mock.Mock(runs={}), lambda e: None, lambda: True)  # its own, so no voice program
        talk.tap(far=True)
        talk._live, talk._muted = True, False
        talk.on_voice({"event": "listening"})
        talk._show("working")
        talk._guard()
        talk._guard_stop()
        talk._say("Hello")
        self.assertEqual([(o["do"], o.get("far")) for o in orders], [("start", True), ("say", True)])  # and no "guard", which is this PC's mic
        orders.clear()
        talk.leave()
        self.assertEqual((talk.phase, talk.far, orders[0]["do"]), ("off", False, "cancel"))
        talk._live = False
        talk.tap()
        self.assertNotIn("far", orders[-1])
        talk.tap(far=True)  # taken over from the phone
        self.assertEqual((orders[-1]["do"], orders[-1]["far"], talk.far), ("start", True, True))

    def test_what_was_asked_from_the_phone_is_never_read_out_here(self):
        def here():
            return [o["text"].strip() for o in orders if o["do"] == "say" and not o.get("far")]
        def there():
            return [o["text"].strip() for o in orders if o["do"] == "say" and o.get("far")]
        for how in ("said", "written"):
            orders, agent = [], mock.Mock(runs={})
            agent.add.return_value = {"id": "r1"}
            talk = Talk(lambda o, start=True: orders.append(o), agent, lambda e: None)
            talk.visitor("iPhone is connected")
            if how == "said":
                talk.tap(far=True)
                for e in ({"event": "listening"}, {"event": "transcribing"}, {"event": "text", "text": "tidy my downloads"}, {"event": "idle"}):
                    talk.on_voice(e)
            else:
                talk.typed("tidy my downloads")
            talk.visitor("")
            talk.leave()                                    # the phone locks while it works
            talk.announce("I tidied them.", run="r1")
            self.assertEqual((here(), there()), ([], []), how)
            talk.visitor("iPhone is connected")             # and comes back
            talk.announce("All done.", run="r1")
            self.assertEqual((here(), there()), ([], ["All done."]), how)
            orders.clear()
            talk.on_voice({"event": "speaking"})
            talk.on_voice({"event": "idle"})
            self.assertEqual(orders, [{"do": "cancel"}])    # the PC listens for its name again
            talk.announce("Another task is done.", run="r2")
            self.assertEqual((here(), there()), ([], ["Another task is done."]))
            talk.on_voice({"event": "idle"})
            talk.tap()                                      # used here again
            talk.end()
            orders.clear()
            talk.announce("Reminder: tea.", soon=True)
            self.assertEqual((here(), there()), (["Reminder: tea."], []))

    def test_the_pc_doesnt_listen_for_its_name_during_a_phone_conversation(self):
        orders = []
        talk = Talk(lambda o, start=True: orders.append(o), mock.MagicMock(runs={}), lambda e: None)
        talk.tap(far=True)
        talk.on_voice({"event": "listening"})
        talk._live = True
        talk.typed("and the calculator")
        self.assertEqual([o.get("far") for o in orders if o["do"] == "cancel"], [True])
        talk.end()
        self.assertEqual([o.get("far") for o in orders if o["do"] == "cancel"], [True, None])

    def test_written_instead_of_said(self):
        agent = mock.Mock(runs={})
        agent.add.return_value = {"id": "r1"}
        talk = Talk(lambda o, start=True: None, agent, lambda e: None)
        talk.typed("open notepad")
        agent.runs["r1"] = 1
        talk.typed("and the calculator")
        self.assertEqual((talk.phase, agent.add.call_args.args, agent.reply.call_args.args), ("off", ("open notepad",), ("r1", "and the calculator")))
        talk.typed("Stop.")
        agent.stop.assert_called_once_with("r1")


if __name__ == "__main__":
    unittest.main()
