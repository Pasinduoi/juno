"""Philips Hue lamps, straight over Bluetooth. No Hue Bridge and no Philips account.

Searching for a lamp takes seconds, so it is done once and the lamp is kept in ~/.juno/lamps.json.
After that Juno connects to it directly (about half a second) and stays connected for a minute.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
from concurrent.futures import TimeoutError as TooLate
from pathlib import Path

SAVED = Path.home() / ".juno" / "lamps.json"
STAY = 60  # seconds; the user's phone can't reach the lamp while Juno is connected
MENTIONED = re.compile(r"\b(lights?|lamps?|bulbs?|bright\w*|dim\w*)\b", re.IGNORECASE)
_POWER, _LEVEL, _WARMTH = (f"932c32bd-{n:04x}-47a2-835a-a8d455b859dd" for n in (2, 3, 4))
# In mireds: a higher number is warmer.
_WHITES = {"candle": 454, "warm": 400, "warm white": 400, "soft white": 366, "white": 290, "neutral": 250, "cool": 190, "cool white": 190, "daylight": 160}
_COOLEST, _WARMEST = 153, 454
_STEPS = {"brighter": 25, "dimmer": -25, "warmer": 70, "cooler": -70}
PAIR = ("The lamp is there, but it doesn't accept this PC yet. Ask the user to close the Hue app, turn the lamp off at the wall for "
        "10 seconds and on again, and tell you straight away. Then use this tool again with search.")


class LampError(Exception):
    pass


async def _search() -> dict[str, str]:
    from bleak import BleakScanner
    found = {}
    for address, (device, sent) in (await BleakScanner.discover(timeout=7, return_adv=True)).items():
        name = sent.local_name or device.name or ""
        if "hue" in name.lower() or any(u.lower().startswith("0000fe0f") for u in (*sent.service_uuids, *sent.service_data)):
            found[address] = name or "Hue lamp"
    return found


def _client(address: str, name: str):
    from bleak import BleakClient
    from bleak.backends.device import BLEDevice
    # A device instead of only its address: with an address, bleak searches first.
    return BleakClient(BLEDevice(address, name, None), timeout=10)


class Lamps:
    def __init__(self, saved: Path = SAVED, search=_search, client=_client) -> None:
        self._saved, self._search, self._client = saved, search, client
        self._open: dict = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._start, self._leave = threading.Lock(), None

    # -- called from any thread; Bluetooth gets one of its own --------------

    def _run(self, work):
        with self._start:
            if self._loop is None:
                self._loop, self._one = asyncio.new_event_loop(), asyncio.Lock()
                threading.Thread(target=self._loop.run_forever, name="lamps", daemon=True).start()
        return asyncio.run_coroutine_threadsafe(self._alone(work), self._loop)

    async def _alone(self, work):
        async with self._one:
            if self._leave:
                self._leave.cancel()
            try:
                return await work
            finally:
                self._leave = self._loop.call_later(STAY, lambda: self._loop.create_task(self._alone(self._let_go())) if self._open else None)

    def wake(self, text: str) -> None:
        """Connects while the model is still reading, when the user speaks of a light."""
        if MENTIONED.search(text) and self.known():
            self._run(self._connect_all()).add_done_callback(lambda done: done.cancelled() or done.exception())

    def use(self, name: str = "", on: bool | None = None, brightness: float | None = None, white: str = "", change: str = "", search: bool = False) -> str:
        white, change = white.strip().lower(), set(re.findall(r"[a-z]+", change.lower())) - {"and"}
        if white and white not in _WHITES:
            raise LampError(f"This lamp only does white light: {', '.join(_WHITES)}.")
        if change - set(_STEPS):
            raise LampError(f"Change can be: {', '.join(_STEPS)}.")
        doing = self._run(self._use(name, on, brightness, white, change, search))
        try:
            return doing.result(45)
        except TooLate as exc:
            doing.cancel()
            raise LampError("The lamp took too long to answer.") from exc

    def known(self) -> dict[str, str]:
        try:
            return {str(a): str(n) for a, n in json.loads(self._saved.read_text("utf-8")).items()}
        except (OSError, ValueError, AttributeError):
            return {}

    # -- on the Bluetooth thread --------------------------------------------

    async def _let_go(self) -> None:
        for client in list(self._open.values()):
            try:
                await client.disconnect()
            except Exception:
                pass
        self._open.clear()

    async def _connect_all(self) -> None:
        for address, name in self.known().items():
            await self._connect(address, name)

    async def _connect(self, address: str, name: str):
        client = self._open.get(address)
        if client and client.is_connected:
            return client
        client = self._client(address, name)
        try:
            await client.connect()
        except Exception as exc:
            raise LampError(f"{name} didn't answer. It may be off at the wall, too far away, or in use by the Hue app on a phone. "
                            "If the PC's Bluetooth is off, it has to be on.") from exc
        self._open[address] = client
        return client

    async def _find(self) -> dict[str, str]:
        await self._let_go()
        try:
            found = await self._search()
        except Exception as exc:
            raise LampError("Bluetooth is off or missing on this PC.") from exc
        if not found:
            raise LampError("No Hue lamp was found over Bluetooth. It has to be on at the wall, near the PC, and not in use by the Hue app on a phone.")
        lamps = {}
        for address, name in found.items():
            try:
                client = await self._connect(address, name)
                try:
                    await client.read_gatt_char(_POWER)
                except Exception:
                    await client.pair()
                    await client.read_gatt_char(_POWER)
                lamps[address] = name if name not in lamps.values() else f"{name} {len(lamps) + 1}"
            except Exception:
                continue
        if not lamps:
            raise LampError(PAIR)
        lamps = self.known() | lamps
        self._saved.parent.mkdir(parents=True, exist_ok=True)
        self._saved.write_text(json.dumps(lamps, indent=1), "utf-8")
        return lamps

    async def _use(self, name: str, on: bool | None, brightness: float | None, white: str, change: set[str], search: bool) -> str:
        lamps = self.known()
        if search or not lamps:
            lamps = await self._find()
        bare = lambda t: re.sub(r"\b(the|my|hue|lights?|lamps?|bulbs?|room|in|all)\b|[^a-z0-9]", "", t.lower())
        # One lamp is always the one that is meant, whatever the user calls it.
        chosen = {a: n for a, n in lamps.items() if bare(name) and bare(name) in bare(n)} or lamps
        said, failed = [], None
        for address, called in chosen.items():
            for again in (True, False):
                try:
                    said.append(f"{called}: {await self._set(await self._connect(address, called), on, brightness, white, change)}")
                    break
                except LampError as exc:
                    failed = exc
                    break
                except Exception as exc:  # the connection was lost without a word
                    self._open.pop(address, None)
                    failed = LampError(f"{called} stopped answering.") if again else LampError(PAIR)
                    failed.__cause__ = exc
        if not said:
            raise failed
        return "\n".join(said)

    @staticmethod
    async def _set(client, on: bool | None, brightness: float | None, white: str, change: set[str]) -> str:
        async def read(what: str) -> int:
            return int.from_bytes(await client.read_gatt_char(what), "little")

        async def write(what: str, value: int, size: int = 1) -> None:
            await client.write_gatt_char(what, value.to_bytes(size, "little"), response=True)

        if on is None and brightness is None and not white and not change:
            return f"on, {max(1, round(await read(_LEVEL) / 2.54))}%" if await read(_POWER) else "off"
        level, warmth = (sum(_STEPS[c] for c in change & pair) for pair in ({"brighter", "dimmer"}, {"warmer", "cooler"}))
        if level and brightness is None:
            brightness = max(1, await read(_LEVEL) / 2.54 + level)
        if on is False or (brightness is not None and brightness <= 0):
            await write(_POWER, 0)
            return "off now."
        await write(_POWER, 1)
        done = ["on"]
        if brightness is not None:
            level = min(100.0, float(brightness))
            await write(_LEVEL, max(1, round(level * 2.54)))
            done.append(f"{round(level)}%")
        if white or warmth:
            await write(_WARMTH, _WHITES[white] if white else min(_WARMEST, max(_COOLEST, await read(_WARMTH) + warmth)), 2)
            done.append(white or ("warmer" if warmth > 0 else "cooler"))
        return ", ".join(done) + " now."


LAMPS = Lamps()
