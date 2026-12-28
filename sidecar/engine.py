"""llama.cpp inference engine wrapper."""

from __future__ import annotations

import gc
import os
import re
import threading
from collections.abc import Generator
from pathlib import Path

try:
    from llama_cpp import Llama
except ImportError:
    # The desktop build leaves llama-cpp-python out and uses llama-server for everything.
    Llama = None

import strata_server
from llama_server import LlamaServer, needs_llama_server

_llm: Llama | LlamaServer | None = None
_lock = threading.Lock()
_cancel_flag = threading.Event()
_chat_profile: str = "gemma"
_is_multimodal: bool = False

# Gemma emits "<start_of_turn>user\\n" — the role word is OUTSIDE the tag.
_TURN_HEADER_RE = re.compile(
    r"<\s*start_of_turn\s*>\s*(?:user|model)\b\s*",
    re.IGNORECASE,
)
_END_TURN_RE = re.compile(
    r"<\s*end_of_turn\s*>\s*",
    re.IGNORECASE,
)
_GEMMA_SPECIAL_RE = re.compile(
    r'<(?:unused\d+|bos|eos|pad)(?:[^>]*)?>|<\|tool_call>.*?<tool_call\|>|<\|tool_call>|<tool_call\|>|<\|"\|>|<\|">',
    re.IGNORECASE | re.DOTALL,
)

# Regex for manually parsing Gemma 4's tool-call text when llama-cpp-python
# doesn't populate choice["message"]["tool_calls"] (the common case with Gemma 4).
# Format: <|tool_call>call:fn_name{…query:<|">query text<|">…}<tool_call|>
_GEMMA_TOOL_CALL_RE = re.compile(
    r'<\|tool_call>call:(\w+)\{.*?query:<\|"\|?>(.*?)<\|"\|?>.*?\}<tool_call\|>',
    re.DOTALL,
)
_GEMMA_STOPS = [
    "<end_of_turn>",
    "<start_of_turn>",
    "<start_of_turn>user",
    "<start_of_turn>model",
    "\n<start_of_turn>user",
    "\n<start_of_turn>model",
    "<|tool_call>",  # stop before Gemma emits its raw function-call token sequence
]

# Qwen / ChatML leakage
_CHATML_TOKEN_RE = re.compile(
    r"<\|im_(?:start|end)\|>(?:user|assistant|system)?\s*",
    re.IGNORECASE,
)
# Match streamed im_end even if split across chunks
_CHATML_IM_END_RE = re.compile(r"<\|im_end\|>", re.IGNORECASE)
_CHATML_SPECIAL_RE = re.compile(r"<\|endoftext\|>", re.IGNORECASE)
_IM_END = "<|" + "im_end|>"
# Strata refuses requests with more than 4 of these.
_QWEN_STOPS = [_IM_END, "<|im_start|>", "<|endoftext|>"]


def _extract_user_text(content: str) -> str:
    if content.startswith("[Instructions:"):
        end = content.find("]\n\n")
        if end != -1:
            return content[end + 3 :].strip()
    return content.strip()


def _is_gemma_turn_echo(accumulated: str, last_user: str) -> bool:
    acc = accumulated.strip().lower()
    user = last_user.strip().lower()
    if not user or not acc.startswith("user "):
        return False
    tail = acc[5:].strip()
    if len(tail) < 15:
        return False
    overlap = min(len(tail), len(user))
    return user[:overlap] == tail[:overlap]


def _parse_gemma_tool_call(content: str) -> tuple[str, str] | None:
    """Extract (function_name, query) from Gemma 4's raw tool-call text.

    llama-cpp-python does not reliably parse Gemma 4's native token format into
    the structured tool_calls field, so we fall back to regex parsing.
    Returns None if the content doesn't contain a recognisable tool call.
    """
    m = _GEMMA_TOOL_CALL_RE.search(content)
    if m:
        return m.group(1), m.group(2).strip()
    return None


def _inject_search_context(
    chat_messages: list[dict], query: str, result: str
) -> None:
    """Embed web-search results as plain text in the last user message.

    Using a structured {"role":"tool"} message is unreliable with Gemma 4 because
    MTMDChatHandler doesn't format it in Gemma's native tool-response token format,
    so the model silently ignores it.  Injecting the results as readable text inside
    the user turn is model-agnostic and always works.
    """
    context_block = (
        f"[Web search results for '{query}']\n"
        f"{result}\n\n"
        "Use the search results above to answer the following question:\n\n"
    )
    for msg in reversed(chat_messages):
        if msg["role"] == "user":
            c = msg["content"]
            if isinstance(c, list):
                # Multimodal content — inject into the text part.
                for part in c:
                    if isinstance(part, dict) and part.get("type") == "text":
                        part["text"] = _prepend_context(part["text"], context_block)
                        break
            else:
                msg["content"] = _prepend_context(c, context_block)
            break


def _prepend_context(text: str, context_block: str) -> str:
    """Insert context_block after any [Instructions:…] prefix so the system
    prompt stays at the top but search results appear before the user question."""
    if text.startswith("[Instructions:"):
        end = text.find("]\n\n")
        if end != -1:
            return text[: end + 3] + context_block + text[end + 3 :]
    return context_block + text


def _find_mmproj(model_path: Path) -> Path | None:
    """Return the first mmproj*.gguf found in the same directory as the model."""
    for candidate in model_path.parent.glob("mmproj*.gguf"):
        return candidate
    return None


def _infer_chat_profile(model_path: str) -> str:
    override = os.environ.get("CHAT_PROFILE", "").strip().lower()
    if override in ("gemma", "qwen"):
        return override

    name = Path(model_path).name.lower()
    if "qwen" in name:
        return "qwen"
    if "gemma" in name:
        return "gemma"
    return "gemma"


def _clean_stream_text(raw: str, profile: str) -> str:
    if profile == "qwen":
        text = _CHATML_TOKEN_RE.sub("", raw)
        text = _CHATML_IM_END_RE.sub("", text)
        return _CHATML_SPECIAL_RE.sub("", text)
    text = _TURN_HEADER_RE.sub("", raw)
    text = _END_TURN_RE.sub("", text)
    return _GEMMA_SPECIAL_RE.sub("", text)


def _stream_stops(profile: str) -> list[str]:
    return _QWEN_STOPS if profile == "qwen" else _GEMMA_STOPS


def _sampling_kwargs() -> dict:
    repeat = float(os.environ.get("REPEAT_PENALTY", "1.05"))
    return {"repeat_penalty": repeat}


def _has_content(v: object) -> bool:
    """Return True if a message content value is non-empty (str or non-empty list)."""
    if isinstance(v, str):
        return bool(v.strip())
    if isinstance(v, list):
        return len(v) > 0
    return False


def _apply_system_prompt(
    chat_messages: list[dict], system: str | None, profile: str
) -> None:
    if not system or not system.strip():
        return
    body = system.strip()
    if profile == "qwen":
        chat_messages.insert(0, {"role": "system", "content": body})
        return
    for msg in reversed(chat_messages):
        if msg["role"] == "user":
            content = msg["content"]
            if isinstance(content, list):
                # Multimodal content — inject into the text part in-place.
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        part["text"] = f"[Instructions: {body}]\n\n{part['text']}"
                        break
            else:
                msg["content"] = f"[Instructions: {body}]\n\n{content}"
            break


def _load_defaults() -> dict:
    cpu = os.cpu_count() or 4
    return {
        "n_ctx": int(os.environ.get("N_CTX", "4096")),
        # Larger batch → faster prompt encoding (tokenising the user message).
        "n_batch": int(os.environ.get("N_BATCH", "512")),
        "n_gpu_layers": int(os.environ.get("N_GPU_LAYERS", "-1")),
        # Generation threads (transformer decode).
        "n_threads": int(os.environ.get("N_THREADS", str(max(1, cpu // 2)))),
        # Prompt-processing threads — can saturate all cores safely.
        "n_threads_batch": int(os.environ.get("N_THREADS_BATCH", str(cpu))),
        "use_mmap": os.environ.get("USE_MMAP", "true").lower() == "true",
        "use_mlock": os.environ.get("USE_MLOCK", "false").lower() == "true",
        # Flash attention: significantly faster on CUDA/Metal; silently ignored on CPU builds.
        "flash_attn": os.environ.get("FLASH_ATTN", "true").lower() == "true",
        # Keep the KV cache on the GPU rather than paging it back to RAM.
        "offload_kqv": os.environ.get("OFFLOAD_KQV", "true").lower() == "true",
    }


def _unload() -> None:
    """Free the current model. Call with _lock held."""
    global _llm
    if isinstance(_llm, LlamaServer):
        _llm.close()
    _llm = None
    gc.collect()


def _start_server(path: Path, mmproj_path: Path | None) -> LlamaServer:
    """The fastest engine that works for this model right now."""
    if strata_server.settings_for(path):
        try:
            return strata_server.StrataServer(path, mmproj_path)
        except (RuntimeError, OSError) as error:
            print(f"Strata didn't start, using llama-server: {error}", flush=True)
    return LlamaServer(path, mmproj_path)


def load_model(model_path: str) -> None:
    global _llm, _chat_profile, _is_multimodal
    path = Path(model_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Model file not found: {path}")
    if path.suffix.lower() != ".gguf":
        raise ValueError(f"Expected a .gguf file, got: {path.name}")

    _chat_profile = _infer_chat_profile(str(path))

    # llama-cpp-python can't open Qwen4, so those models run in llama-server.
    is_qwen4 = needs_llama_server(path)
    if is_qwen4 or Llama is None:
        if is_qwen4:
            _chat_profile = "qwen"
        mmproj_path = _find_mmproj(path)
        with _lock:
            _unload()
            _is_multimodal = False
            _llm = _start_server(path, mmproj_path)
            _is_multimodal = _llm.pictures
        return

    opts = _load_defaults()

    llama_kwargs: dict = {
        "model_path": str(path),
        "n_ctx": opts["n_ctx"],
        "n_batch": opts["n_batch"],
        "n_gpu_layers": opts["n_gpu_layers"],
        "n_threads": opts["n_threads"],
        "n_threads_batch": opts["n_threads_batch"],
        "use_mmap": opts["use_mmap"],
        "use_mlock": opts["use_mlock"],
        "flash_attn": opts["flash_attn"],
        "offload_kqv": opts["offload_kqv"],
        "verbose": False,
    }

    # Detect multimodal projector and wire up MTMDChatHandler when found.
    mmproj_path = _find_mmproj(path)
    _is_multimodal = False
    if mmproj_path is not None:
        try:
            from llama_cpp.llama_chat_format import MTMDChatHandler  # noqa: PLC0415
            llama_kwargs["chat_handler"] = MTMDChatHandler(
                clip_model_path=str(mmproj_path)
            )
            _is_multimodal = True
        except Exception:  # noqa: BLE001
            pass  # fall back to text-only if multimodal setup fails

    # Only set chat_format when NOT using a custom chat_handler (they conflict).
    if not _is_multimodal:
        if _chat_profile == "gemma":
            llama_kwargs["chat_format"] = "gemma"
        else:
            env_format = os.environ.get("CHAT_FORMAT", "").strip()
            llama_kwargs["chat_format"] = env_format or None

    with _lock:
        _unload()

        try:
            _llm = Llama(**llama_kwargs)
        except TypeError:
            # Older llama-cpp-python builds don't recognise all kwargs; retry with base set.
            for k in ("flash_attn", "offload_kqv", "n_threads_batch"):
                llama_kwargs.pop(k, None)
            _llm = Llama(**llama_kwargs)


def is_loaded() -> bool:
    return _llm is not None


def current_server() -> Llama | LlamaServer | None:
    """The loaded engine. The agent can only use it when it's a LlamaServer."""
    return _llm


def stopping() -> threading.Event:
    """Set when the user presses Stop."""
    return _cancel_flag


def begin() -> None:
    """Before something that comes ahead of an answer: an older Stop doesn't count for it."""
    _cancel_flag.clear()


def is_multimodal() -> bool:
    return _is_multimodal


def get_chat_profile() -> str:
    return _chat_profile


def busy() -> bool:
    """Whether the chat is answering."""
    return _lock.locked()


def cancel_generation() -> None:
    _cancel_flag.set()


_WEB_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": (
                "Search the internet for current information, recent events, live prices, "
                "scores, news, or anything that may have changed since your training cut-off. "
                "Always call this when the user asks about something time-sensitive or current."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "A few words that the right page would contain, such as: python downloads latest release. Leave out months and years unless the user named one.",
                    }
                },
                "required": ["query"],
            },
        },
    }
]


# Marks a piece of the model's thinking, so main.py can tell it from the answer.
THINKING = "__THINKING__:"
# The most a model may think before it has to answer, in tokens.
_THINKING_BUDGET = 20000
_ANSWER_ROOM = 5000  # context kept free for the answer
# Strata ends the thinking with this sentence when the budget is spent.
_THOUGHT_ENOUGH = "I have thought about this long enough"
# Juno puts this there instead, so the model sorts out what it really finished.
_OUT_OF_TIME = """

I'm out of thinking time, so I stop working things out here. The question I was in the middle of is NOT finished, however close it looks, and running out of time doesn't mean it has no solution. In my reply I give an answer only for what I settled and checked above, and for plain facts I know for certain. For anything else I say in one line that I didn't finish it, with no answer, no guess and no further working.

Going through each thing that was asked, settled or not finished:
"""
_OUT_OF_TIME_NOTICE = ("\n\n*I ran out of thinking time on this one, so be careful with anything unfinished or unsure. "
                       "One question at a time gives each more room.*")


def _thinking_budget(messages: list[dict], context: int) -> int:
    """How much it may think and still have room to answer. Long chats leave less."""
    size = 0
    for message in messages:
        parts = message["content"] if isinstance(message["content"], list) else [{"text": message["content"]}]
        size += sum(len(p["text"]) // 3 if p.get("text") else 1500 for p in parts)
    return max(1000, min(_THINKING_BUDGET, context - size - _ANSWER_ROOM))


def _think_then_answer(messages: list[dict], max_tokens: int, budget: int, **options) -> Generator[dict, None, None]:
    """One reply, thinking first. Steps in when the thinking is cut short."""
    options.update(stream=True, think=True)
    stream = _llm.create_chat_completion(
        messages=messages, max_tokens=max_tokens + budget, thinking_budget_tokens=budget, **options)
    thoughts = ""
    for chunk in stream:
        thoughts += (chunk["choices"][0].get("delta") or {}).get("reasoning_content") or ""
        cut = thoughts.find(_THOUGHT_ENOUGH, max(0, len(thoughts) - 1000))
        if cut < 0:
            yield chunk
            continue
        stream.close()
        unfinished = {"role": "assistant", "content": "", "reasoning_content": thoughts[:cut].rstrip() + _OUT_OF_TIME}
        for chunk in _llm.create_chat_completion(
                messages=[*messages, unfinished], continue_final_message=True,
                max_tokens=max_tokens + 1500, thinking_budget_tokens=1500, **options):
            if chunk["choices"][0].get("finish_reason"):
                yield {"choices": [{"delta": {"content": _OUT_OF_TIME_NOTICE}}]}
            yield chunk
        return


def _stream_text(chat_messages: list[dict], max_tokens: int, temperature: float,
                 profile: str, last_user_text: str, think: bool = False) -> Generator[str, None, None]:
    """Inner streaming loop — shared by the normal path and the post-tool path."""
    assert _llm is not None
    think = think and isinstance(_llm, LlamaServer)
    options = {"temperature": temperature, "stop": _stream_stops(profile), **_sampling_kwargs()}
    if think:
        budget = _thinking_budget(chat_messages, _llm.context_size)
        stream = _think_then_answer(chat_messages, max_tokens, budget, **options)
    else:
        stream = _llm.create_chat_completion(messages=chat_messages, stream=True, max_tokens=max_tokens, **options)

    raw = ""
    cleaned_len = 0
    out = ""
    cut_off = False
    for chunk in stream:
        if _cancel_flag.is_set():
            break
        choice = chunk["choices"][0]
        cut_off = choice.get("finish_reason") == "length"
        delta = choice.get("delta") or {}
        thought = delta.get("reasoning_content")
        if thought and think:
            yield THINKING + thought
        token = delta.get("content") or ""
        if not token:
            continue

        raw += token
        cleaned = _clean_stream_text(raw, profile)
        piece = cleaned[cleaned_len:]
        cleaned_len = len(cleaned)
        if not piece:
            continue

        out += piece
        if profile == "gemma" and _is_gemma_turn_echo(out, last_user_text):
            break

        yield piece

        if choice.get("finish_reason"):
            break

    # Stops llama-server straight away when the user cancels.
    if isinstance(_llm, LlamaServer):
        stream.close()

    if cut_off:
        yield "\n\n*This answer reached its length limit. Write “continue” for the rest.*"
        return

    # If the model produced nothing it likely hit the <|tool_call> stop token,
    # meaning it wanted to search but internet is off.  Give a helpful nudge.
    if not out.strip():
        yield "I'd need to search the web for that — enable the 🌐 globe icon to turn on internet access."


def stream_chat(
    messages: list[dict],
    system: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    internet_enabled: bool = False,
    think: bool = False,
    question: str = "",
) -> Generator[str, None, None]:
    global _llm
    if _llm is None:
        raise RuntimeError("Model is not loaded")

    _cancel_flag.clear()
    profile = _chat_profile

    # Preserve multimodal list content as-is; only filter truly empty messages.
    chat_messages = [
        {"role": m["role"], "content": m["content"]}
        for m in messages
        if _has_content(m.get("content", ""))
    ]

    if not chat_messages:
        raise ValueError("No messages to send")

    # Extract last user text for echo-detection (handle both str and list content).
    last_user_text = ""
    for msg in reversed(chat_messages):
        if msg["role"] == "user":
            c = msg["content"]
            if isinstance(c, list):
                raw = next(
                    (p["text"] for p in c if isinstance(p, dict) and p.get("type") == "text"),
                    "",
                )
            else:
                raw = c
            last_user_text = _extract_user_text(raw)
            break

    _apply_system_prompt(chat_messages, system, profile)

    if temperature is None:
        temperature = float(os.environ.get("TEMPERATURE", "0.7"))
    if max_tokens is None:
        max_tokens = int(os.environ.get("MAX_TOKENS", "1024"))

    with _lock:
        # ── Internet / tool-calling path ──────────────────────────────────
        if internet_enabled:
            from search import read_links, search_and_read  # noqa: PLC0415
            import json as _json  # noqa: PLC0415

            # Pages the user links to are simply read.
            links = list(dict.fromkeys(u.rstrip(".,;:!?") for u in re.findall(r"https?://[^\s<>\"')\]]+", question)))
            if links:
                yield f"__SEARCHING__:{links[0]}"
                _inject_search_context(chat_messages, links[0], read_links(links, question))
                yield from _stream_text(chat_messages, max_tokens, temperature, profile, last_user_text, think)
                return

            # Non-streaming probe: the model sees the full conversation and
            # decides whether a web search is warranted.  We trust this decision:
            # - Follow-up/contextual messages ("send me links to them") → no search
            #   → fall through to normal streaming so the model uses conversation history
            # - Time-sensitive questions ("BTC price right now") → tool call emitted
            #   → search and inject results as plain-text context
            probe = _llm.create_chat_completion(
                messages=chat_messages,
                tools=_WEB_TOOLS,
                tool_choice="auto",
                stream=False,
                max_tokens=128,
                temperature=0.1,
            )
            probe_choice = probe["choices"][0]

            # Extract query: structured tool_calls first, then Gemma 4's native format.
            tool_calls = (probe_choice.get("message") or {}).get("tool_calls") or []
            query: str | None = None

            if tool_calls:
                tc = tool_calls[0]
                fn_args = tc.get("function", {}).get("arguments", "{}")
                try:
                    query = _json.loads(fn_args).get("query", "")
                except Exception:  # noqa: BLE001
                    query = fn_args
            else:
                raw_content = (probe_choice.get("message") or {}).get("content") or ""
                parsed = _parse_gemma_tool_call(raw_content)
                if parsed:
                    _fn_name, query = parsed

            if query:
                # Search needed — inject results as plain text and stream the answer.
                yield f"__SEARCHING__:{query}"
                result = search_and_read(query, question)
                _inject_search_context(chat_messages, query, result)
            # Whether or not we searched, stream the final answer.
            # If no search: full conversation context lets the model handle
            # follow-up/contextual messages correctly.
            yield from _stream_text(
                chat_messages, max_tokens, temperature, profile, last_user_text, think
            )
            return

        # ── Normal streaming path (no internet) ───────────────────────────
        yield from _stream_text(
            chat_messages, max_tokens, temperature, profile, last_user_text, think
        )
