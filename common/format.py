"""The ONE place that decides what the model sees.

Both text/build_dataset.py (training) and app/server.py (chatting) build prompts
with these functions. If training and chatting formatted conversations even
slightly differently, the model would be answering a kind of prompt it never
trained on, and quality drops. Keeping one copy of this logic prevents that.

Shapes used here:
  message  = {"sender": str, "is_elliot": bool, "text": str, "media": [str], "timestamp": str}
  turn     = {"sender": str, "is_elliot": bool, "text": str, "start": str, "end": str}
  chat     = [{"role": "system"|"user"|"assistant", "content": str}, ...]  (what mlx-lm trains on)
"""
from __future__ import annotations

PLATFORM_NAMES = {"imessage": "iMessage", "instagram": "Instagram DMs"}

# How each media type is written into the text the model sees.
MEDIA_PLACEHOLDERS = {
    "photo": "[photo]",
    "video": "[video]",
    "gif": "[gif]",
    "sticker": "[sticker]",
    "voice": "[voice message]",
    "link": "[link]",
    "file": "[file]",
}


def render_message(msg: dict) -> str:
    """Text of one message plus placeholders for any media it carried."""
    parts = []
    text = (msg.get("text") or "").strip()
    if text:
        parts.append(text)
    for kind in msg.get("media") or []:
        placeholder = MEDIA_PLACEHOLDERS.get(kind, f"[{kind}]")
        # A shared link is often already in the text as "[link]" after scrubbing.
        if placeholder not in text:
            parts.append(placeholder)
    return " ".join(parts)


def build_turns(messages: list[dict]) -> list[dict]:
    """Merge back-to-back messages from the same sender into one turn.

    Separate texts are kept on separate lines, so "lol\\nwait\\nwhat" means three
    texts sent in a row. The app splits on newlines to show them as bubbles.
    """
    turns: list[dict] = []
    for msg in messages:
        line = render_message(msg)
        if not line:
            continue
        if turns and turns[-1]["sender"] == msg["sender"]:
            turns[-1]["text"] += "\n" + line
            turns[-1]["end"] = msg.get("timestamp", "")
        else:
            turns.append({
                "sender": msg["sender"],
                "is_elliot": bool(msg.get("is_elliot")),
                "text": line,
                "start": msg.get("timestamp", ""),
                "end": msg.get("timestamp", ""),
            })
    return turns


def system_prompt(elliot_name: str, platform: str, is_group: bool,
                  facts: str | None = None, examples: list[str] | None = None) -> str:
    """Short system line. `facts`/`examples` are optional extras (memory, few-shot baseline)."""
    where = PLATFORM_NAMES.get(platform, platform)
    chat_kind = "a group chat" if is_group else "a one-on-one chat"
    prompt = (
        f"You are {elliot_name}, texting friends in {chat_kind} on {where}. "
        f"Reply exactly how {elliot_name} would. Separate texts go on separate lines."
    )
    if facts:
        prompt += f"\n\nThings that are true about {elliot_name}:\n{facts.strip()}"
    if examples:
        prompt += examples_block(elliot_name, examples)
    return prompt


def examples_block(elliot_name: str, examples: list[str]) -> str:
    """Real example replies pasted into the prompt (used only for the untrained baseline)."""
    return f"\n\nExamples of how {elliot_name} texts:\n" + "\n---\n".join(examples)


def build_chat(context_turns: list[dict], *, elliot_name: str, platform: str, is_group: bool,
               reply: str | None = None, max_context_chars: int | None = None,
               facts: str | None = None, examples: list[str] | None = None) -> list[dict]:
    """Turn a conversation into chat messages for the model.

    Friends' turns become one "user" message with "Name: text" lines (group
    chats can have several people talk in a row). Elliot's turns become
    "assistant" messages. If `reply` is given (training), it is appended as the
    final assistant message, which is the part the model learns to produce.
    """
    turns = list(context_turns)

    # Keep the most recent turns that fit in the character budget.
    if max_context_chars is not None:
        kept, total = [], 0
        for turn in reversed(turns):
            total += len(turn["text"]) + len(turn["sender"]) + 2
            if kept and total > max_context_chars:
                break
            kept.append(turn)
        turns = list(reversed(kept))

    # Chat templates expect a user message first, so drop leading Elliot turns.
    while turns and turns[0]["is_elliot"]:
        turns.pop(0)

    chat = [{"role": "system", "content": system_prompt(
        elliot_name, platform, is_group, facts=facts, examples=examples)}]
    for turn in turns:
        if turn["is_elliot"]:
            chat.append({"role": "assistant", "content": turn["text"]})
        else:
            lines = "\n".join(f"{turn['sender']}: {line}" for line in turn["text"].split("\n"))
            if chat[-1]["role"] == "user":
                chat[-1]["content"] += "\n" + lines
            else:
                chat.append({"role": "user", "content": lines})

    if reply is not None:
        chat.append({"role": "assistant", "content": reply})
    return chat


def split_reply(text: str) -> list[str]:
    """Model output -> list of separate texts (bubbles)."""
    return [line.strip() for line in text.strip().split("\n") if line.strip()]
