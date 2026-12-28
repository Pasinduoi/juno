"""Juno away from this PC: a small website, only for the owner's own devices on their Tailscale network.

What somebody has to get past, in this order:
1. Tailscale. The site listens on this PC only, and `tailscale serve` hands it to the private network, on a
   port that Funnel (the public internet) can't use. Anything that came through Funnel is refused as well.
2. The owner's Tailscale account, which Tailscale itself writes on every request.
3. A passkey (Face ID, fingerprint or PIN) of a device that was paired with a code shown on this PC.
   It is asked for whenever the page is opened, and again after 15 minutes away.
Nothing is kept in cookies, because a browser shares those with other sites on this address.
The screen can only be looked at, only while a task runs, and only when that is switched on at the PC.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import APIRouter, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

FILE = Path.home() / ".juno" / "remote.json"
PORT = 8771  # on this PC
OUTSIDE = 8447  # on the Tailscale network. Funnel can only use 443, 8443 and 10000.
AWAY = 15 * 60  # seconds without the page before the passkey is needed again
LONGEST = 8 * 3600
CODE_TIME, CODE_TRIES = 180, 5
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
PAGE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent / "build")) / "remote"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_TAILSCALE = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe"


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def tailscale(*args: str) -> str:
    done = subprocess.run([str(_TAILSCALE), *args], capture_output=True, text=True, encoding="utf-8", timeout=20,
                          stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW, check=False)
    if done.returncode:
        raise OSError((done.stderr or done.stdout).strip()[:300] or "Tailscale didn't answer.")
    return done.stdout


class Network:
    """Who owns this PC on Tailscale, and what it is called there."""

    def __init__(self) -> None:
        self.name = self.owner = ""

    def look(self) -> None:
        if not _TAILSCALE.is_file():
            raise OSError("Tailscale isn't installed on this PC.")
        state = json.loads(tailscale("status", "--json"))
        if state.get("BackendState") != "Running":
            raise OSError("Tailscale isn't connected. Sign in to it first.")
        me = state["Self"]
        name, owner = me["DNSName"].rstrip("."), state["User"][str(me["UserID"])]["LoginName"]
        if not name or not owner or me.get("Tags"):
            raise OSError("This PC has no owner on Tailscale, so Juno can't tell who is who.")
        self.name, self.owner = name.lower(), owner.lower()

    def share(self, on: bool) -> None:
        """Only this one port. Whatever else the owner shares stays as it is."""
        if on:
            tailscale("serve", "--bg", f"--https={OUTSIDE}", f"http://127.0.0.1:{PORT}")
            served = json.loads(tailscale("serve", "status", "--json") or "{}")
            if any(allowed and at.endswith(f":{OUTSIDE}") for at, allowed in (served.get("AllowFunnel") or {}).items()):
                tailscale("serve", f"--https={OUTSIDE}", "off")
                raise OSError("Tailscale would show this to the whole internet, so it was turned off again.")
        else:
            tailscale("serve", f"--https={OUTSIDE}", "off")


class Remote:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.network = Network()
        self.data: dict = {"on": False, "screen": False, "devices": [], "log": []}
        try:
            self.data.update(json.loads(FILE.read_text("utf-8")))
        except (OSError, ValueError):
            pass
        self.error = ""
        self._server: uvicorn.Server | None = None
        self._code: dict | None = None  # {"hash", "until", "tries"}
        self._asked: dict[str, dict] = {}  # what a device has to sign, once
        self._sessions: dict[str, dict] = {}
        self.live: Live | None = None

    # ── kept on disk ──────────────────────────────────────────────────

    def save(self) -> None:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        new = FILE.with_suffix(".new")
        new.write_text(json.dumps(self.data), "utf-8")
        new.replace(FILE)

    def note(self, what: str, device: str = "") -> None:
        with self.lock:
            self.data["log"] = [{"at": time.time(), "what": what, "device": device}, *self.data["log"]][:50]
            self.save()

    # ── on and off, from the PC ───────────────────────────────────────

    def start(self) -> None:
        """When Juno starts. Turning it on is only ever done in Settings."""
        if self.data["on"]:
            threading.Thread(target=self._keep_trying, daemon=True).start()

    def _keep_trying(self) -> None:
        """Juno can start with Windows, before Tailscale is connected."""
        while self.data["on"] and not (self._server and not self.error):
            self._open()
            if self.error:
                time.sleep(20)

    def _open(self) -> None:
        try:
            self.network.look()
            if self._server is None:
                self._server = uvicorn.Server(uvicorn.Config(
                    site, host="127.0.0.1", port=PORT, log_level="critical", access_log=False, server_header=False, proxy_headers=False,
                    ws_max_size=64 * 1024, ws_ping_interval=20, ws_ping_timeout=20, limit_concurrency=40, timeout_graceful_shutdown=2))
                threading.Thread(target=self._server.run, daemon=True).start()
                for _ in range(50):
                    if self._server.started:
                        break
                    time.sleep(.1)
                else:
                    raise OSError("Another program uses the port that the site needs.")
            self.network.share(True)
            self.error = ""
        except (OSError, KeyError, ValueError, subprocess.TimeoutExpired) as exc:
            self._shut()
            self.error = str(exc) if isinstance(exc, OSError) else "Tailscale didn't answer as expected."

    def _shut(self) -> None:
        self.lock_out()
        if self._server:
            self._server.should_exit = True
            self._server = None

    def switch(self, on: bool) -> None:
        with self.lock:
            self.data["on"] = on
            self.save()
        if on:
            self._open()
        else:
            self._shut()
            self.error = ""
            try:
                self.network.share(False)
            except (OSError, subprocess.TimeoutExpired):
                pass  # nothing answers there any more
        self.note("Turned on" if on else "Turned off")

    def lock_out(self, device: str = "") -> None:
        """Every open page has to show its passkey again."""
        with self.lock:
            self._sessions = {k: s for k, s in self._sessions.items() if device and s["device"] != device}
            self._asked, self._code = {}, None
            if self.live and (not device or self.live.device == device):
                self.live.close()

    def state(self) -> dict:
        return {
            "on": self.data["on"], "screen": self.data["screen"], "error": self.error, "installed": _TAILSCALE.is_file(),
            "url": self.url() if self.network.name else "", "connected": self.live.name if self.live else "",
            "devices": [{k: d[k] for k in ("id", "name", "added", "last")} for d in self.data["devices"]], "log": self.data["log"][:12],
        }

    def url(self) -> str:
        return f"https://{self.network.name}:{OUTSIDE}"

    # ── pairing and signing in ────────────────────────────────────────

    def new_code(self) -> str:
        if not self._server or self.error:
            raise ValueError(self.error or "Turn it on first.")
        code = "".join(secrets.choice(LETTERS) for _ in range(8))
        with self.lock:
            self._code = {"hash": _hash(code), "until": time.time() + CODE_TIME, "tries": CODE_TRIES}
        return code

    def _check_code(self, code: str) -> None:
        with self.lock:
            now = self._code
            if not now or now["until"] < time.time() or now["tries"] <= 0:
                self._code = None
                raise HTTPException(403, "That code has run out. Make a new one in Juno on your PC.")
            now["tries"] -= 1
            if not secrets.compare_digest(now["hash"], _hash("".join(c for c in code.upper() if c in LETTERS))):
                self.note("Wrong pairing code")
                raise HTTPException(403, "That code isn't right.")

    def _ask(self, challenge: bytes, **more) -> str:
        with self.lock:
            now = time.time()
            self._asked = {k: a for k, a in self._asked.items() if a["until"] > now}
            if len(self._asked) >= 20:
                raise HTTPException(429, "Too many tries. Wait a minute.")
            key = secrets.token_urlsafe(24)
            self._asked[key] = {"challenge": challenge, "until": now + 120, **more}
            return key

    def _asked_for(self, key: str) -> dict:
        with self.lock:
            asked = self._asked.pop(key, None)  # once only
        if not asked or asked["until"] < time.time():
            raise HTTPException(403, "That took too long. Try again.")
        return asked

    def pair(self, code: str, name: str) -> dict:
        import webauthn
        from webauthn.helpers import base64url_to_bytes, structs

        self._check_code(code)
        challenge = secrets.token_bytes(32)
        options = webauthn.generate_registration_options(
            rp_id=self.network.name, rp_name="Juno", user_name="Juno", user_display_name="Juno", user_id=b"juno-owner", challenge=challenge,
            authenticator_selection=structs.AuthenticatorSelectionCriteria(
                resident_key=structs.ResidentKeyRequirement.PREFERRED, user_verification=structs.UserVerificationRequirement.REQUIRED),
            exclude_credentials=[structs.PublicKeyCredentialDescriptor(id=base64url_to_bytes(d["id"])) for d in self.data["devices"]])
        key = self._ask(challenge, kind="pair", name=" ".join(name.split())[:40] or "Device", code=self._code["hash"])
        return {"key": key, "options": json.loads(webauthn.options_to_json(options))}

    def paired(self, key: str, credential: dict) -> str:
        import webauthn
        from webauthn.helpers import bytes_to_base64url

        asked = self._asked_for(key)
        with self.lock:
            fits = asked["kind"] == "pair" and self._code and self._code["hash"] == asked["code"] and self._code["until"] > time.time()
        if not fits:
            raise HTTPException(403, "That code has run out. Make a new one in Juno on your PC.")
        try:
            done = webauthn.verify_registration_response(credential=credential, expected_challenge=asked["challenge"], expected_rp_id=self.network.name,
                                                         expected_origin=self.url(), require_user_verification=True)
        except Exception as exc:  # noqa: BLE001 - whatever is wrong with it, it isn't a pairing
            raise HTTPException(403, "The passkey wasn't accepted.") from exc
        with self.lock:
            self._code = None
            self.data["devices"].append({"id": bytes_to_base64url(done.credential_id), "key": bytes_to_base64url(done.credential_public_key),
                                         "count": done.sign_count, "name": asked["name"], "added": time.time(), "last": time.time()})
        self.note("Paired", asked["name"])
        return self._session(self.data["devices"][-1])

    def sign_in(self) -> dict:
        import webauthn
        from webauthn.helpers import base64url_to_bytes, structs

        if not self.data["devices"]:
            raise HTTPException(409, "No device has been paired yet.")
        challenge = secrets.token_bytes(32)
        options = webauthn.generate_authentication_options(
            rp_id=self.network.name, challenge=challenge, user_verification=structs.UserVerificationRequirement.REQUIRED,
            allow_credentials=[structs.PublicKeyCredentialDescriptor(id=base64url_to_bytes(d["id"])) for d in self.data["devices"]])
        return {"key": self._ask(challenge, kind="in"), "options": json.loads(webauthn.options_to_json(options))}

    def signed_in(self, key: str, credential: dict) -> str:
        import webauthn
        from webauthn.helpers import base64url_to_bytes

        asked = self._asked_for(key)
        device = next((d for d in self.data["devices"] if d["id"] == credential.get("id")), None)
        if asked["kind"] != "in" or not device:
            self.note("Refused an unknown passkey")
            raise HTTPException(403, "This device isn't paired with Juno.")
        try:
            done = webauthn.verify_authentication_response(
                credential=credential, expected_challenge=asked["challenge"], expected_rp_id=self.network.name, expected_origin=self.url(),
                credential_public_key=base64url_to_bytes(device["key"]), credential_current_sign_count=device["count"], require_user_verification=True)
        except Exception as exc:  # noqa: BLE001
            self.note("Refused a passkey", device["name"])
            raise HTTPException(403, "The passkey wasn't accepted.") from exc
        with self.lock:
            device.update(count=done.new_sign_count, last=time.time())
        self.note("Signed in", device["name"])
        return self._session(device)

    def _session(self, device: dict) -> str:
        token, now = secrets.token_urlsafe(32), time.time()
        with self.lock:
            self._sessions = {k: s for k, s in self._sessions.items() if s["seen"] > now - AWAY}
            self._sessions[_hash(token)] = {"device": device["id"], "name": device["name"], "since": now, "seen": now}
        return token

    def session(self, token: object) -> dict | None:
        """Who this is, and it counts as being there."""
        now = time.time()
        with self.lock:
            found = self._sessions.get(_hash(token)) if isinstance(token, str) else None
            if not found or found["seen"] < now - AWAY or found["since"] < now - LONGEST or not self.data["on"]:
                return None
            found["seen"] = now
            return found

    def forget(self, device: str) -> None:
        with self.lock:
            name = next((d["name"] for d in self.data["devices"] if d["id"] == device), "")
            self.data["devices"] = [d for d in self.data["devices"] if d["id"] != device]
            self.save()
        self.lock_out(device)
        self.note("Removed", name)


remote = Remote()


# ── the site ──────────────────────────────────────────────────────────

site = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def refused(headers, needs_origin: bool) -> str:
    """Why a request can't come from the owner's own device over Tailscale, or ""."""
    me = remote.network
    if not remote.data["on"] or not me.name or not me.owner:
        return "off"
    if headers.get("tailscale-funnel-request"):
        return "funnel"
    if headers.get("host", "").lower() != f"{me.name}:{OUTSIDE}":
        return "host"
    if headers.get("tailscale-user-login", "").lower() != me.owner:
        return "owner"
    origin = headers.get("origin")
    if (needs_origin or origin) and origin != remote.url():
        return "origin"
    return ""


@site.middleware("http")
async def only_the_owner(request: Request, call_next):
    if refused(request.headers, request.method != "GET"):
        answer = JSONResponse({"detail": "Not allowed"}, 403)
    elif int(request.headers.get("content-length") or 0) > 32 * 1024 or (request.method != "GET" and "content-length" not in request.headers):
        answer = JSONResponse({"detail": "Too much"}, 413)
    else:
        answer = await call_next(request)
    here = f"wss://{remote.network.name}:{OUTSIDE}"
    answer.headers.update({
        "Content-Security-Policy": f"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; font-src 'self' data:; "
                                   f"connect-src 'self' {here}; worker-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "Cross-Origin-Opener-Policy": "same-origin",
        "Cross-Origin-Resource-Policy": "same-origin", "Strict-Transport-Security": "max-age=31536000",
        "Permissions-Policy": "microphone=(self), camera=(), geolocation=(), display-capture=()",
        "Cache-Control": "public, max-age=31536000, immutable" if request.url.path.startswith("/assets/") and answer.status_code == 200 else "no-store",
    })
    return answer


class Pair(BaseModel):
    code: str = Field(max_length=20)
    name: str = Field("", max_length=80)


class Signed(BaseModel):
    key: str = Field(max_length=80)
    credential: dict


@site.post("/api/pair")
def _pair(body: Pair) -> dict:
    return remote.pair(body.code, body.name)


@site.post("/api/paired")
def _paired(body: Signed) -> dict:
    return {"token": remote.paired(body.key, body.credential)}


@site.post("/api/sign-in")
def _sign_in() -> dict:
    return remote.sign_in()


@site.post("/api/signed-in")
def _signed_in(body: Signed) -> dict:
    return {"token": remote.signed_in(body.key, body.credential)}


_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".webp": "image/webp", ".png": "image/png", ".svg": "image/svg+xml",
          ".woff2": "font/woff2", ".woff": "font/woff", ".webmanifest": "application/manifest+json"}


@site.get("/{path:path}")
def _file(path: str) -> FileResponse:
    root = PAGE.resolve()
    wanted = (root / (path or "remote.html")).resolve()
    if not wanted.is_relative_to(root) or not wanted.is_file() or wanted.suffix not in _TYPES:
        raise HTTPException(404, "Not found")
    return FileResponse(wanted, media_type=_TYPES[wanted.suffix])


class Live:
    """The line to the page that is open. There is only ever one."""

    def __init__(self, socket: WebSocket, session: dict, token: str) -> None:
        self.socket, self.device, self.name, self.token = socket, session["device"], session["name"], token
        self.loop = asyncio.get_running_loop()
        self.out: asyncio.Queue = asyncio.Queue(maxsize=600)
        self.watching = -1  # the monitor that is looked at
        self.over = asyncio.Event()

    def close(self) -> None:
        self.loop.call_soon_threadsafe(self.over.set)

    def send(self, item: dict | bytes) -> None:
        """From any thread."""
        self.loop.call_soon_threadsafe(self._put, item)

    def _put(self, item) -> None:
        try:
            self.out.put_nowait(item)
        except asyncio.QueueFull:
            self.over.set()  # the device is gone, or far too slow

    async def write(self) -> None:
        while True:
            item = await self.out.get()
            await (self.socket.send_bytes(item) if isinstance(item, bytes) else self.socket.send_text(json.dumps(item)))

    async def follow(self) -> None:
        """What the task is doing."""
        from agent import manager
        from voice_api import talk

        before = ""
        while True:
            run = manager.runs.get(talk.run)
            now = {"event": "run", "run": _told(run.data) if run else None, "usable": manager.state()["usable"], "screen": remote.data["screen"]}
            if (text := json.dumps(now)) != before:
                before = text
                self._put(now)
            await asyncio.sleep(.4)

    async def show_screen(self) -> None:
        from agent import manager
        from agent_desktop import DesktopError, monitor_picture
        from voice_api import talk

        before, told = b"", ""
        while True:
            await asyncio.sleep(.45)
            why = ("" if self.watching >= 0 else "off") or ("" if remote.data["screen"] else "The live screen is switched off on your PC.") or (
                "" if manager.busy() else "Shows your screen while Juno works.")
            talk.visitor(f"{self.name} {'is connected' if why else 'sees your screen'}")
            if not why and self.out.qsize() < 20:
                try:
                    count, picture = await self.loop.run_in_executor(None, monitor_picture, self.watching)
                    if picture != before and self.watching >= 0:
                        before = picture
                        self._put(b"\x02" + bytes([count]) + picture)
                except DesktopError as exc:
                    why = str(exc)
                except OSError:
                    why = "Your PC's screen can't be seen right now."
            if why != told:
                told = why
                before = b"" if why else before
                if why != "off":
                    self._put({"event": "screen", "why": why})

    async def read(self) -> None:
        from voice_api import voice

        while True:
            message = await self.socket.receive()
            if message["type"] == "websocket.disconnect":
                return
            if remote.session(self.token) is None:
                return
            if (sound := message.get("bytes")) is not None:
                if len(sound) <= 16384 and len(sound) % 2 == 0:
                    voice.feed(sound)
                continue
            try:
                order = Told.model_validate_json(message.get("text") or "")
            except ValueError:
                continue
            await self.loop.run_in_executor(None, self._do, order)

    def _do(self, order: Told) -> None:
        from agent import manager
        from voice_api import installed, talk

        try:
            if order.do == "watch":
                self.watching = order.monitor
            elif order.do in ("tap", "say") and not manager.state()["usable"]:
                raise ValueError("Wait until the model is ready.")
            elif order.do == "tap":
                if not installed():
                    raise ValueError("Voice isn't installed on your PC.")
                talk.tap(far=True)
            elif order.do == "say":
                talk.typed(order.text)
            elif order.do == "end" and talk.far:
                talk.end()
            elif order.do == "stop":
                talk.halt()
            elif order.do == "fresh":
                talk.end()
                talk.fresh()
            elif order.do == "answer":
                manager.decide(order.id, order.decision, order.text)
        except (ValueError, KeyError, OSError) as exc:
            self.send({"event": "problem", "message": str(exc) or "That didn't work."})


class Told(BaseModel):
    do: Literal["here", "tap", "end", "stop", "fresh", "say", "answer", "watch"]
    text: str = Field("", max_length=4000)
    id: str = Field("", max_length=80)
    decision: Literal["allow", "deny"] = "deny"
    monitor: int = Field(-1, ge=-1, le=8)


def _told(data: dict) -> dict:
    """What the page shows of a task: only since the last message, and nothing of what files or commands contained."""
    steps = data["steps"]
    last = next((i for i in range(len(steps) - 1, -1, -1) if steps[i]["kind"] == "user"), -1)
    return {
        "id": data["id"], "status": data["status"], "error": data.get("error", ""),
        "steps": [{k: (s[k][-6000:] if k == "text" else s[k][:200] if k == "target" else s[k]) for k in ("id", "kind", "text", "tool", "target", "status") if s.get(k)}
                  for s in steps[last + 1:][-30:]],
        "approvals": [{k: a.get(k, "") for k in ("id", "tool", "target", "reason")} for a in data["approvals"]],
    }


@site.websocket("/api/live")
async def _live(socket: WebSocket) -> None:
    if refused(socket.headers, needs_origin=True):
        await socket.close(1008)
        return
    await socket.accept()
    try:
        token = (await asyncio.wait_for(socket.receive_json(), 5)).get("token")
    except (TimeoutError, ValueError, KeyError, AttributeError, WebSocketDisconnect):
        await socket.close(1008)
        return
    session = remote.session(token)
    if not session:
        await socket.close(4401)
        return
    from voice_api import talk, voice

    live = Live(socket, session, token)
    if remote.live:
        remote.live.over.set()
    remote.live = live
    voice.listeners.add(live.send)
    voice.far_line = live.send
    talk.visitor(f"{live.name} is connected")
    voice.far_ear = lambda rate, pcm: live.send(b"\x01" + rate.to_bytes(4, "little") + pcm)
    live.send(talk.state())
    parts = [asyncio.create_task(c) for c in (live.read(), live.write(), live.follow(), live.show_screen(), live.over.wait(), _expire(live))]
    try:
        await asyncio.wait(parts, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for part in parts:
            part.cancel()
        voice.listeners.discard(live.send)
        if remote.live is live:  # nobody took over
            remote.live = voice.far_ear = voice.far_line = None
            talk.visitor("")
            await live.loop.run_in_executor(None, talk.leave)  # the task itself goes on
        try:
            await socket.close(4401 if remote.session(token) is None else 1000)
        except RuntimeError:
            pass


async def _expire(live: Live) -> None:
    """The page says every few seconds that it is on screen. When that stops, or it has been long enough, the line closes."""
    while True:
        await asyncio.sleep(5)
        with remote.lock:
            found = remote._sessions.get(_hash(live.token))
            now = time.time()
            if not found or found["seen"] < now - 45 or found["since"] < now - LONGEST:
                return


# ── what Juno's own window can do; main.py protects these with the app's token ──

router = APIRouter(prefix="/remote")


class Switches(BaseModel):
    on: bool | None = None
    screen: bool | None = None


@router.get("")
def get_state() -> dict:
    return remote.state()


@router.put("")
def put_state(body: Switches) -> dict:
    if body.screen is not None and body.screen != remote.data["screen"]:
        with remote.lock:
            remote.data["screen"] = body.screen
        remote.note("Live screen on" if body.screen else "Live screen off")
    if body.on is not None:
        remote.switch(body.on)
    return remote.state()


@router.post("/pair")
def new_code() -> dict:
    import segno

    try:
        code = remote.new_code()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    # After the # so that it is never sent to a server or kept in a log.
    picture = segno.make(f"{remote.url()}/#{code}", error="m")
    return {"code": f"{code[:4]} {code[4:]}", "seconds": CODE_TIME, "url": remote.url(), "qr": ["".join("1" if c else "0" for c in row) for row in picture.matrix]}


@router.post("/lock")
def lock() -> dict:
    remote.lock_out()
    remote.note("Locked from the PC")
    return remote.state()


@router.delete("/devices/{device}")
def forget(device: str) -> dict:
    remote.forget(device)
    return remote.state()
