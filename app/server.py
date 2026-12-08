"""Elliot-GPT chat app. Local only: listens on 127.0.0.1, nothing leaves this Mac.

Run:
  .venv/bin/python -m app.server --echo                         # demo mode, no model (UI testing)
  .venv/bin/python -m app.server                                # untrained base model
  .venv/bin/python -m app.server --adapter adapters/elliot-4b   # fine-tuned Elliot
Then open http://127.0.0.1:7860

Personal touches (all git-ignored): put a photo at config/avatar.jpg (or .png) and
facts in config/elliot_facts.md.
"""
from __future__ import annotations

import argparse
import random
from pathlib import Path

from flask import Flask, jsonify, request, send_file, send_from_directory

from common.config import ROOT, load_config
from common.format import build_chat, build_turns, split_reply
from common.model import DEFAULT_MODEL

STATIC = Path(__file__).parent / "static"
app = Flask(__name__, static_folder=None)
STATE: dict = {}

DEMO_REPLIES = ["lmaooo", "wait what\nno way", "bro 😭", "nah\nthat's crazy", "ok bet", "say less", "[photo]"]


def read_facts() -> list[str]:
    path = ROOT / "config" / "elliot_facts.md"
    if not path.exists():
        return []
    lines = [ln.strip().lstrip("-*").strip() for ln in path.read_text().splitlines()]
    return [ln for ln in lines if ln and not ln.startswith("<!--") and "___" not in ln]


def chat_from_request(body: dict) -> list[dict]:
    """UI history -> the same chat format used in training (common/format.py)."""
    cfg = STATE["cfg"]
    messages = [{"sender": h["sender"], "is_elliot": bool(h.get("is_elliot")), "text": h["text"],
                 "media": [], "timestamp": ""} for h in body.get("history", []) if h.get("text")]
    turns = build_turns(messages)[-cfg["settings"]["context_turns"]:]
    return build_chat(turns, elliot_name=cfg["elliot"]["name"], platform=body.get("platform", "imessage"),
                      is_group=bool(body.get("is_group")),
                      max_context_chars=cfg["settings"]["max_context_chars"])


@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/static/<path:name>")
def static_files(name):
    return send_from_directory(STATIC, name)


@app.get("/avatar")
def avatar():
    for ext in ("jpg", "jpeg", "png", "webp"):
        p = ROOT / "config" / f"avatar.{ext}"
        if p.exists():
            return send_file(p)
    return send_from_directory(STATIC, "default_avatar.svg")


@app.get("/api/info")
def info():
    cfg, model = STATE["cfg"], STATE.get("model")
    mode = "demo" if model is None else "fine-tuned" if model.adapter else "untrained"
    return jsonify(elliot=cfg["elliot"]["name"], me=cfg["me"]["name"], mode=mode,
                   model=getattr(model, "model_name", None), adapter=getattr(model, "adapter", None),
                   facts=read_facts())


@app.post("/api/chat")
def chat():
    body = request.get_json(force=True)
    convo = chat_from_request(body)
    if not any(m["role"] == "user" for m in convo):
        return jsonify(texts=[])
    model = STATE.get("model")
    reply = random.choice(DEMO_REPLIES) if model is None else model.reply(convo)
    return jsonify(texts=split_reply(reply))


@app.post("/api/prompt")
def prompt():
    """Debug: the exact chat + prompt text the model would see for this history."""
    convo = chat_from_request(request.get_json(force=True))
    model = STATE.get("model")
    return jsonify(chat=convo, prompt=model.prompt_for(convo) if model else None)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--adapter", type=Path, help="LoRA folder from training, e.g. adapters/elliot-4b")
    ap.add_argument("--echo", action="store_true", help="Demo mode: canned replies, no model loaded")
    ap.add_argument("--port", type=int, default=7860)
    args = ap.parse_args()

    STATE["cfg"] = load_config()
    if not args.echo:
        from common.model import ElliotModel
        print("Loading model (first run downloads it)...")
        STATE["model"] = ElliotModel(args.model, args.adapter)
    print(f"Elliot-GPT running at http://127.0.0.1:{args.port}")
    app.run(host="127.0.0.1", port=args.port, threaded=True)


if __name__ == "__main__":
    main()
