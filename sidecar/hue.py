"""Philips Hue lights, through the Hue Bridge on the home network.

The first time, the user presses the round button on the bridge, and the bridge gives Juno
a key. The key is kept in ~/.juno/hue.json and only ever sent to that bridge.
"""

from __future__ import annotations

import colorsys
import ipaddress
import json
import re
from pathlib import Path

import httpx

KEY_FILE = Path.home() / ".juno" / "hue.json"
FIND = "https://discovery.meethue.com"
PRESS = ("The Hue Bridge doesn't know Juno yet. Ask the user to press the round button on top of the Hue Bridge "
         "and tell you when it's done, then use this tool again within 30 seconds.")
_COLOURS = {
    "red": "#ff0000", "orange": "#ff7a00", "yellow": "#ffd000", "green": "#00ff30", "cyan": "#00e5ff", "teal": "#00c8a8", "blue": "#0030ff",
    "purple": "#8000ff", "violet": "#9a40ff", "pink": "#ff3fa0", "magenta": "#ff00ff", "turquoise": "#20e0d0", "gold": "#ffb000", "lavender": "#b090ff",
}
_WHITES = {"candle": 500, "warm": 400, "warm white": 400, "soft white": 366, "white": 290, "neutral": 250, "cool": 190, "cool white": 190, "daylight": 160}


class HueError(Exception):
    pass


class Hue:
    def __init__(self, key_file: Path = KEY_FILE, client: httpx.Client | None = None) -> None:
        self._file = key_file
        # The bridge signs its own certificate, so it can't be checked the usual way. It is on the home network.
        self._bridge = client or httpx.Client(verify=False, timeout=6, trust_env=False)

    def _find(self) -> str:
        try:
            found = httpx.get(FIND, timeout=8).json()
            address = str(ipaddress.ip_address(found[0]["internalipaddress"]))
        except (httpx.HTTPError, ValueError, LookupError, TypeError) as exc:
            raise HueError("No Hue Bridge was found on this network.") from exc
        if not ipaddress.ip_address(address).is_private:
            raise HueError("The Hue Bridge has to be on the home network.")
        return address

    def _ask(self, method: str, address: str, path: str, body: dict | None = None):
        try:
            answer = self._bridge.request(method, f"https://{address}/api{path}", json=body).json()
        except (httpx.HTTPError, ValueError) as exc:
            raise HueError("The Hue Bridge didn't answer. Check that it is on.") from exc
        error = answer[0].get("error") if isinstance(answer, list) and answer else None
        if error:
            raise HueError(PRESS if error.get("type") in (1, 101) else f"The Hue Bridge refused: {error.get('description')}")
        return answer

    def _connect(self) -> tuple[str, str]:
        try:
            saved = json.loads(self._file.read_text("utf-8"))
            address, key = saved["address"], saved["key"]
        except (OSError, ValueError, LookupError, TypeError):
            address = self._find()
            key = self._ask("POST", address, "", {"devicetype": "juno#pc"})[0]["success"]["username"]
            self._save(address, key)
            return address, key
        try:
            self._ask("GET", address, f"/{key}/lights")
        except HueError as exc:
            if str(exc) == PRESS:  # the bridge has forgotten Juno
                self._file.unlink(missing_ok=True)
                return self._connect()
            moved = self._find()  # the router may have given it another address
            if moved == address:
                raise
            self._ask("GET", moved, f"/{key}/lights")
            self._save(moved, key)
            address = moved
        return address, key

    def _save(self, address: str, key: str) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        self._file.write_text(json.dumps({"address": address, "key": key}), "utf-8")

    def use(self, name: str = "", on: bool | None = None, brightness: float | None = None, colour: str = "", scene: str = "") -> str:
        address, key = self._connect()
        lights = self._ask("GET", address, f"/{key}/lights")
        rooms = {i: r for i, r in self._ask("GET", address, f"/{key}/groups").items() if r.get("type") in ("Room", "Zone")}
        scenes = self._ask("GET", address, f"/{key}/scenes") if scene else {}
        if on is None and brightness is None and not colour and not scene:
            return self._describe(lights, rooms)

        body: dict = {}
        if on is not None:
            body["on"] = bool(on)
        if brightness is not None:
            level = min(100.0, max(0.0, float(brightness)))
            body |= {"on": True, "bri": max(1, round(level * 2.54))} if level else {"on": False}
        if colour:
            body = {"on": True} | body | self._colour(colour)
        path, called = self._target(name, lights, rooms)
        if scene:
            group = path.split("/")[2] if path.startswith("/groups/") else ""
            match = [i for i, s in scenes.items() if s["name"].lower() == scene.strip().lower() and (group in ("", "0") or s.get("group") == group)]
            if not match:
                names = sorted({s["name"] for s in scenes.values() if group in ("", "0") or s.get("group") == group})
                raise HueError(f"There is no scene called {scene}. There are: {', '.join(names) or 'none'}.")
            path, body = f"/groups/{scenes[match[0]].get('group', '0')}/action", {"scene": match[0]}
        answer = self._ask("PUT", address, f"/{key}{path}", body)
        failed = [a["error"]["description"] for a in answer if "error" in a]
        if failed:
            return f"{called}: done, except: {'; '.join(failed)}"
        return f"{called}: done."

    @staticmethod
    def _target(name: str, lights: dict, rooms: dict) -> tuple[str, str]:
        """The light or room that is meant, however it was heard."""
        bare = lambda t: re.sub(r"\b(the|my|light|lights|lamp|room|in|all)\b|[^a-z0-9]", "", t.lower())
        wanted = bare(name)
        if not wanted:
            return "/groups/0/action", "All lights"
        for exact in (True, False):
            for kind, things in (("groups", rooms), ("lights", lights)):
                fits = [(i, t["name"]) for i, t in things.items()
                        if (bare(t["name"]) == wanted if exact else bare(t["name"]) and (wanted in bare(t["name"]) or bare(t["name"]) in wanted))]
                if len(fits) == 1:
                    return f"/{kind}/{fits[0][0]}/{'action' if kind == 'groups' else 'state'}", fits[0][1]
        raise HueError(f"Which light? There are: {', '.join([r['name'] for r in rooms.values()] + [l['name'] for l in lights.values()])}.")

    @staticmethod
    def _colour(colour: str) -> dict:
        colour = colour.strip().lower()
        if colour in _WHITES:
            return {"ct": _WHITES[colour]}
        code = _COLOURS.get(colour, colour)
        if not re.fullmatch(r"#[0-9a-f]{6}", code):
            raise HueError(f"Unknown colour. Use a hex code such as #ff8800, or: {', '.join([*_COLOURS, *_WHITES])}.")
        hue, strength, _ = colorsys.rgb_to_hsv(*(int(code[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        return {"hue": round(hue * 65535), "sat": round(strength * 254)}

    @staticmethod
    def _describe(lights: dict, rooms: dict) -> str:
        def state(light: dict) -> str:
            now = light["state"]
            if not now.get("reachable", True):
                return "not reachable"
            return f"on, {round(now['bri'] / 2.54)}%" if now.get("on") and "bri" in now else "on" if now.get("on") else "off"

        lines = [f"Room {r['name']}: {', '.join(lights[i]['name'] for i in r['lights'] if i in lights)}" for r in rooms.values()]
        return "\n".join(lines + [f"Light {l['name']}: {state(l)}" for l in lights.values()]) or "The bridge has no lights."
