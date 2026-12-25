"""Format chat messages into a Gemma-compatible prompt string."""

from typing import Literal

Role = Literal["system", "user", "assistant"]


def format_gemma_prompt(messages: list[dict[str, str]]) -> str:
    """Build a Gemma turn-based prompt from message history."""
    parts: list[str] = []

    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "").strip()
        if not content:
            continue

        if role == "system":
            # Gemma has no native system role; fold into user turn.
            parts.append(f"<start_of_turn>user\n{content}<end_of_turn>\n")
        elif role == "user":
            parts.append(f"<start_of_turn>user\n{content}<end_of_turn>\n")
        elif role == "assistant":
            parts.append(f"<start_of_turn>model\n{content}<end_of_turn>\n")

    parts.append("<start_of_turn>model\n")
    return "".join(parts)
