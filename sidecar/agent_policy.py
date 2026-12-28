"""What the agent may do by itself, what needs the user's OK, and what is off limits.

These rules keep honest mistakes and bad web pages from doing damage. They are not a
sandbox: a command that the user approves runs with the user's full permissions.

Levels:
  ask     every change needs an OK
  folder  file work inside the allowed folders is automatic; commands, deletes and
          anything outside those folders need an OK, and so does each app it uses
  full    nothing asks (default), not even sending messages, which is on purpose.
          Only buying or paying in an app asks. File tools can look and read
          in AppData, except where sign-ins are kept, but not change it. Other private
          data stays closed to them, and Juno's own window can't be clicked. Commands can
          reach anything the user can.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from agent_desktop import APP_TOOLS, Desktop, DesktopError, screen_in_front

LEVELS = ("ask", "folder", "full")
HOME = Path.home()

_PRIVATE_DIRS = {
    ".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker", ".juno", ".claude",
    ".pi", ".codex", ".password-store", "appdata", "$recycle.bin",
    "system volume information",
}
_PRIVATE_FILE = re.compile(
    r"^(\.env(\..*)?|.*\.(pem|key|pfx|p12|ppk|kdbx|jks|ovpn|rdp|wallet)|id_(rsa|dsa|ecdsa|ed25519).*"
    r"|\.git-credentials|\.npmrc|\.pypirc|_?\.?netrc|credentials(\..*)?|secrets?(\..*)?|wallet\.dat"
    r"|claude\.json|\.claude\.json)$",
    re.IGNORECASE,
)
# Full access may look and read in AppData, on purpose, but not
# where apps keep passwords, cookies and sign-ins. This goes by name, so it leans towards
# blocking too much. Names in lower case.
_SIGN_IN_DIRS = {
    "local storage", "session storage", "indexeddb", "leveldb", "network", "sessions", "webstorage", "service worker", "domstore",
    "protect", "credentials", "crypto", "vault", "tokenbroker", "identitycache", "oneauth", "systemcertificates",
    "github cli", "gcloud", "filezilla", "tdata", "signal", "1password", "bitwarden", "keepass", "keepassxc",
    "lastpass", "dashlane", "proton pass", "exodus", "electrum", "atomic", "ethereum",
}
_SIGN_IN_NAME = re.compile(
    r"token(?!iz)|credential|passw|secret|cookie|log-?ins?\b|loginusers|(^|[^a-z])sessions?(\.|_|$)|bound sessions|sessionstore|session-state|sessionrestore|sessionid|accountstate|accounts?([^a-z]|info|$)|logininfo|loginfo|authdebug|vault|wallet|oauth|(^|[^a-z])auth([^a-z]|$)"
    r"|^(local state|web data|account web data|key[34]\.db|cert\d+\.db|ssfn\d+|hosts\.yml|rclone\.conf|winscp\.ini)"
    r"|\.(vscdb|ldb|kdbx?|cer|crt|der|p7b|jwt|asc|gpg)(\.|$)",
    re.IGNORECASE,
)
_RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d|conin\$|conout\$)(\..*)?$", re.IGNORECASE)


_MEMORY_FILES = re.compile(r"\.juno\b.{0,80}?(\bmemory\b|\*)|\bcues\.md\b", re.IGNORECASE | re.DOTALL)

# Who may reach Juno from outside is only decided in its own Settings (sidecar/remote.py).
_AWAY = re.compile(r"\.juno\b.{0,80}?\bremote\b|\bremote\.json\b|\b(8447|8771)\b", re.IGNORECASE | re.DOTALL)


@dataclass
class Context:
    """The parts of a run that the rules depend on."""
    folders: list[Path]
    level: str = "full"
    known_urls: set[str] = field(default_factory=set)
    allowed: set[str] = field(default_factory=set)  # exact actions OK'd for this run
    desktop: Desktop = field(default_factory=Desktop)
    cleared: tuple | None = None  # the app action that was last let through
    reminders: object = None
    guesses: dict[str, set[str]] = field(default_factory=dict)  # addresses it made up, for each site
    doubted: set[str] = field(default_factory=set)  # steps it was asked to think about once more


@dataclass
class Verdict:
    decision: str  # "allow" | "ask" | "deny"
    reason: str = ""
    target: str = ""  # what the user sees: the command, path or address
    input: dict = field(default_factory=dict)  # replaces the tool's own arguments
    key: str = ""  # what "allow for this task" covers; the exact action unless set
    clears: tuple | None = None


class PathError(ValueError):
    pass


def resolve(raw: object, base: Path) -> Path:
    """Turn what the model wrote into one real path, following links."""
    text = str(raw or "").strip().strip('"').removeprefix("@")
    if "\0" in text:
        raise PathError("That path isn't valid.")
    git_style = re.match(r"^/([a-zA-Z])(/.*)?$", text)
    if git_style:
        text = f"{git_style[1]}:{git_style[2] or '/'}"
    if text.replace("/", "\\").startswith("\\\\"):
        raise PathError("Network and device paths are off limits.")
    if text == "~" or text.startswith(("~/", "~\\")):
        text = str(HOME) + text[1:]
    path = Path(text) if text else base
    if re.match(r"^[a-zA-Z]:(?![\\/])", text):
        raise PathError("Use a full path, such as C:\\folder\\file.txt.")
    if not path.is_absolute():
        path = base / path
    path = Path(os.path.realpath(path))
    if str(path).startswith("\\\\"):
        raise PathError("Network and device paths are off limits.")
    for part in path.parts[1:]:
        if ":" in part or _RESERVED.match(part) or part != part.rstrip(". "):
            raise PathError("That file name isn't allowed.")
    return path


def _holds_sign_ins(path: Path) -> bool:
    """For AppData: whether passwords, cookies or sign-ins are probably kept here."""
    parts = [p.lower() for p in path.parts]
    inside = parts[parts.index("appdata") + 1:]
    return (any(p in _SIGN_IN_DIRS or _SIGN_IN_NAME.search(p) for p in inside)
            # Claude's settings hold its sign-in and other services' keys.
            or path.name.lower().endswith("config.json") and any(p.startswith("claude") for p in inside))


def is_private(path: Path, open_appdata: bool = False) -> bool:
    if _PRIVATE_FILE.match(path.name):
        return True
    private = {p.lower() for p in path.parts} & _PRIVATE_DIRS
    if open_appdata and private == {"appdata"}:
        return _holds_sign_ins(path)
    return bool(private)


def _system_dirs() -> list[Path]:
    names = ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")
    return [Path(os.path.realpath(os.environ[n])) for n in names if os.environ.get(n)]


def _inside(path: Path, folders: list[Path]) -> bool:
    return any(path == f or path.is_relative_to(f) for f in folders)


def check_folder(raw: str) -> Path:
    """Validate a folder the user wants the agent to work in."""
    path = resolve(raw, HOME)
    if not path.is_dir():
        raise PathError("That folder doesn't exist.")
    if path == Path(path.anchor) or path == HOME or path in HOME.parents:
        raise PathError("Choose a folder inside this one, so the agent can't reach everything.")
    if is_private(path) or _inside(path, _system_dirs()):
        raise PathError("That folder holds system files or private data. Choose another.")
    return path


def _check_path(ctx: Context, tool: str, path: Path, change: bool) -> tuple[str, str]:
    if is_private(path, open_appdata=ctx.level == "full" and not change):
        if change and ctx.level == "full" and not is_private(path, open_appdata=True):
            return "deny", "Files in AppData can be read, but not changed."
        return "deny", "This location holds private or app data and is off limits."
    if change and _inside(path, _system_dirs()):
        return "deny", "Windows and installed programs are off limits."
    if ctx.level == "full":
        return "allow", ""
    if not _inside(path, ctx.folders):
        return "ask", "Outside the folders you gave the agent."
    if change and ".git" in (p.lower() for p in path.parts):
        return "ask", "Changes a project's Git internals."
    if change and ctx.level == "ask":
        return "ask", "You chose to approve every change."
    return "allow", ""


def _homepage(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    return (parts.path in ("", "/") and not parts.query and not parts.fragment
            and not parts.username and host.count(".") <= 2 and len(host) <= 40)


_GUESSES = 3


def _guessing(ctx: Context, address: str) -> str:
    """The refusal, once it has made up several addresses on one site. It would go on for minutes.
    Searches, home pages and addresses from the user, a search or a page don't count."""
    url = re.sub(r"^view-source:", "", address.strip(), flags=re.I)
    code = url != address.strip()  # the page's code, which has nothing that its text doesn't
    if not re.match(r"(https?://)?[\w-]+(\.[\w-]+)+(:\d+)?/\S*$", url, re.I):
        return ""
    url = (url if "://" in url else f"https://{url}").rstrip("/")
    known = {u.partition("://")[2] for u in ctx.known_urls}
    if not code and (urlsplit(url).query or _homepage(url) or url.partition("://")[2] in known):
        return ""
    vain = getattr(ctx.desktop, "searched_in_vain", None)
    if vain and vain(urlsplit(url).netloc):
        return ("You have searched several pages of this site and it isn't there. Don't look further on it. "
                "Answer the user now: say what you found, and that the site doesn't give the rest.")
    if code and not ctx.guesses.get("view-source"):
        ctx.guesses["view-source"] = {url}  # only the first time, because the user may have asked for the code
        return ("A page's code almost never holds more than the page shows, and it is long. If the page doesn't give what you look for, "
                "answer the user and say so. Only if the user asked for the code itself, try this again.")
    made_up = ctx.guesses.setdefault(urlsplit(url).netloc.lower(), set())
    if url not in made_up and len(made_up) >= _GUESSES:
        return ("You have tried several made-up addresses on this site, so what you are looking for isn't there. Don't look further on it. "
                "Answer the user now: say what you found, and that the site doesn't give the rest.")
    made_up.add(url)
    return ""


def _judge(ctx: Context, tool: str, args: dict) -> Verdict:
    base = ctx.folders[0]
    if tool in ("read", "list_files", "find_files"):
        path = resolve(args.get("path"), base)
        decision, reason = _check_path(ctx, tool, path, change=False)
        return Verdict(decision, reason, str(path), {"path": str(path)})

    if tool in ("write", "edit"):
        if not args.get("path"):
            return Verdict("deny", "A file path is needed.")
        path = resolve(args["path"], base)
        decision, reason = _check_path(ctx, tool, path, change=True)
        return Verdict(decision, reason, str(path), {"path": str(path)})

    if tool == "move_file":
        if not args.get("from") or not args.get("to"):
            return Verdict("deny", "Both paths are needed.")
        source, target = resolve(args["from"], base), resolve(args["to"], base)
        checks = [_check_path(ctx, tool, p, change=True) for p in (source, target)]
        worst = next((c for want in ("deny", "ask") for c in checks if c[0] == want), checks[0])
        if source in ctx.folders:
            worst = ("deny", "The working folder itself can't be moved.")
        return Verdict(worst[0], worst[1], f"{source}  →  {target}",
                       {"from": str(source), "to": str(target)})

    if tool == "trash_file":
        if not args.get("path"):
            return Verdict("deny", "A path is needed.")
        path = resolve(args["path"], base)
        decision, reason = _check_path(ctx, tool, path, change=True)
        if path in ctx.folders or any(f.is_relative_to(path) for f in ctx.folders):
            decision, reason = "deny", "The working folder itself can't be deleted."
        elif decision == "allow" and ctx.level != "full":
            decision, reason = "ask", "Deletes need your OK."
        return Verdict(decision, reason, str(path), {"path": str(path)})

    if tool == "web_search":
        query = str(args.get("query", "")).strip()
        if not query:
            return Verdict("deny", "A search query is needed.")
        if len(query) > 200:
            return Verdict("deny", "Use a shorter search query.")
        return Verdict("allow", "", query)

    if tool == "web_fetch":
        url = str(args.get("url", "")).strip()
        if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
            return Verdict("deny", "Only http and https addresses work.")
        guessing = _guessing(ctx, url)
        if guessing:
            return Verdict("deny", guessing)
        looks = f"\nLooking for: {args['find']}"[:200] if args.get("find") else f"\nPart {args['part']}" if args.get("part") else ""
        # A made-up address can carry private text out, so only known ones are automatic.
        if ctx.level == "full" or url.rstrip("/") in ctx.known_urls or _homepage(url):
            return Verdict("allow", "", url + looks)
        return Verdict("ask", "This address didn't come from you, a search or a page it read.", url + looks, key=f"web_fetch\n{url}")

    if tool == "powershell":
        command = str(args.get("command", ""))
        if not command.strip():
            return Verdict("deny", "A command is needed.")
        if _MEMORY_FILES.search(command):  # by hand, it would get around the checks
            return Verdict("deny", "Juno's memory is changed with the memory tool, not with commands.")
        if _AWAY.search(command):
            return Verdict("deny", "Reaching Juno from other devices is only changed by the user, in Settings, Away.")
        if ctx.level != "full":
            return Verdict("ask", "Commands run with your full access to this PC.", command)
        return Verdict("allow", "", command)

    if tool in APP_TOOLS:
        return _judge_app(ctx, tool, args)

    if tool == "see_screen":
        blocked, front = screen_in_front()
        if blocked:
            return Verdict("deny", blocked)
        if ctx.level != "full":
            return Verdict("ask", "The agent takes one picture of each of your monitors.", f"Screen, with {front} in front", key="screen")
        return Verdict("allow", "", front)

    # Harmless and easy to undo, so these don't ask at any level.
    if tool == "remind":
        return Verdict("allow", "", str(args.get("text") or "Look at the reminders")[:300])
    if tool == "memory":  # agent.py checks what may be saved; it can't reach any other file
        return Verdict("allow", "", " ".join(str(args.get(k)) for k in ("do", "name", "text") if args.get(k))[:300])
    if tool == "lights":
        parts = (args.get("name") or "Lamp", {True: "on", False: "off"}.get(args.get("on")), args.get("white"), args.get("change"),
                 f"{args['brightness']}%" if args.get("brightness") is not None else None)
        return Verdict("allow", "", ", ".join(str(p) for p in parts if p))

    return Verdict("deny", f"The tool {tool} isn't available.")


def _judge_app(ctx: Context, tool: str, args: dict) -> Verdict:
    try:
        plan = ctx.desktop.plan(tool, args)
    except DesktopError:
        # Nothing to judge, such as an outdated number. The tool explains it to the agent
        # and can't act, because nothing was cleared.
        return Verdict("allow")
    verdict = Verdict("allow", "", plan.summary, clears=plan.key)
    if plan.blocked:
        verdict.decision, verdict.reason = "deny", plan.blocked
    elif plan.address and (guessing := _guessing(ctx, plan.address)):
        verdict.decision, verdict.reason = "deny", guessing
    elif plan.doubt and plan.doubt not in ctx.doubted:
        ctx.doubted.add(plan.doubt)
        verdict.decision, verdict.reason = "deny", plan.doubt
    elif plan.spends:
        verdict.decision, verdict.reason = "ask", "This could cost money. Check what it is and how much."
    elif plan.sends and ctx.level != "full":
        verdict.decision, verdict.reason = "ask", "Check who it goes to and what it says. This can't be undone."
    elif ctx.level == "ask" and plan.changes:
        verdict.decision, verdict.reason = "ask", "You chose to approve every change."
    elif ctx.level != "full" and plan.app:
        verdict.decision, verdict.reason = "ask", "The agent can see and use this app if you agree."
        verdict.key, verdict.target = f"app\n{plan.app}", f"{plan.app}: {plan.summary}"
    return verdict


# Commands that delete, send or switch off, by name. Like the rest here it catches honest
# mistakes, not every possible way to do it.
_FINAL_COMMAND = re.compile(
    r"(?<![\w.-])(remove-\w+|uninstall-\w+|clear-(content|disk|recyclebin|eventlog|itemproperty)|ri|rm|rmdir|rd|del|erase"
    r"|format-volume|format(\.com)?\s+[a-z]:|diskpart|sdelete|cipher|shutdown|(stop|restart)-computer|reg(\.exe)?\s+delete"
    r"|git\s+(reset|clean|push)|send-mailmessage)(?![\w-])"
    r"|\.delete\(|::delete|deletefile|deletedirectory|rmtree|os\.(remove|unlink)|\.unlink\("
    r"|-method\s+[\"']?(post|put|patch|delete)", re.IGNORECASE)


def spoken_question(tool: str, args: dict, verdict: Verdict) -> str:
    """In a spoken conversation words can be misheard, so what can't be undone is read back
    first, at every level. Returns the question, or nothing when none is needed."""
    if tool in APP_TOOLS and verdict.clears and verdict.clears[1]:
        action, _, text = verdict.target.partition("\n\n")
        app = action.split("\n")[0].rpartition(" in ")[2]
        where = action.partition("\nWhere: ")[2]
        return f"I'm about to send this in {app}, in the window {where}: {' '.join(text.split())[:300]}. Shall I? Say yes or no."
    command = str(args.get("command", ""))
    if tool == "powershell" and _FINAL_COMMAND.search(command):
        names = re.findall(r"[^\\/\"'\s;|(){}=,]+\.\w{1,5}(?![\w\\/(])|(?<=[\\/])[^\\/\"';|(){}]+(?=[\"'])", command)
        about = ", ".join(dict.fromkeys(n.strip() for n in names[:4]))
        return ("I'm about to run a command that can't be undone" + (f", about {about}" if about else "")
                + ". It's on the screen. Shall I? Say yes or no.")
    return ""


def judge(ctx: Context, tool: str, args: dict) -> Verdict:
    try:
        verdict = _judge(ctx, tool, args if isinstance(args, dict) else {})
    except (PathError, ValueError, OSError) as exc:
        return Verdict("deny", str(exc) or "That isn't valid.")
    verdict.key = verdict.key or f"{tool}\n{verdict.target}"
    if verdict.decision == "ask" and verdict.key in ctx.allowed:
        verdict.decision = "allow"
    return verdict
