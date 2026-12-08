"""Instagram DMs -> processed/messages/instagram.jsonl

Reads the JSON "Download your information" export unzipped anywhere under
rawdata/instagram/. Finds every message_N.json file, keeps only chats Elliot is
in, and prints totals only.

Run:  .venv/bin/python -m ingest.instagram
      .venv/bin/python -m ingest.instagram --export path/to/unzipped/export
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from common.config import ROOT, first_name, load_config, normalize_name
from ingest.scrub import scrub

# Lines Instagram writes itself rather than a person typing them.
SYSTEM_LINES = [re.compile(p, re.I) for p in (
    r"^liked a message$",
    r"^reacted .{1,8} to your message",
    r"^.{0,60} sent an attachment\.?$",
    r"^.{0,60} shared a story\.?$",
    r"^you sent an attachment\.?$",
    r"^.{0,60} (started|missed|ended) (a |the )?(video|audio) (chat|call)",
    r"^(video|audio) (chat|call) ended",
    r"^.{0,60} (named the group|changed the group|added .{1,60} to the group|left the group|removed .{1,60} from the group)",
    r"^.{0,60} changed the theme",
    r"^this message was unsent\.?$",
    r"^unsent a message",
)]


def fix_text(s: str | None) -> str:
    """Undo Instagram's broken encoding.

    The export writes each byte of UTF-8 text as its own character, so an emoji
    like 😂 shows up as 'ð\\x9f\\x98\\x82'. Re-reading those characters as bytes
    and decoding them as UTF-8 gives the real text back.
    """
    if not s:
        return ""
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s  # already fine


def is_system_line(text: str) -> bool:
    return any(p.search(text) for p in SYSTEM_LINES)


def media_of(msg: dict) -> list[tuple[str, str]]:
    """[(kind, uri)] for anything attached to a message."""
    out = []
    for key, kind in (("photos", "photo"), ("videos", "video"), ("gifs", "gif"), ("audio_files", "voice")):
        for item in msg.get(key) or []:
            out.append((kind, item.get("uri", "")))
    if msg.get("sticker"):
        out.append(("sticker", msg["sticker"].get("uri", "")))
    if msg.get("share"):
        out.append(("link", ""))
    return out


def find_threads(export_dir: Path) -> dict[Path, list[Path]]:
    """{thread folder: [message_1.json, message_2.json, ...]}"""
    threads: dict[Path, list[Path]] = {}
    for f in sorted(export_dir.rglob("message_*.json")):
        threads.setdefault(f.parent, []).append(f)
    return threads


def resolve_uri(uri: str, thread_dir: Path) -> str:
    """Media URIs are relative to the export's top folder; find which ancestor that is."""
    if not uri:
        return ""
    for base in [thread_dir, *thread_dir.parents]:
        candidate = base / uri
        if candidate.exists():
            return str(candidate)
    return ""


def ingest(export_dir: Path, cfg: dict, out_path: Path) -> dict:
    elliot_name, me_name = cfg["elliot"]["name"], cfg["me"]["name"]
    elliot_ig = {normalize_name(n) for n in cfg["elliot"].get("instagram_names") or []}
    me_ig = {normalize_name(n) for n in cfg["me"].get("instagram_names") or []}
    friend_names = {normalize_name(k): v for k, v in cfg["friends"].items()}

    def name_for(display: str) -> str:
        key = normalize_name(display)
        if key in elliot_ig:
            return elliot_name
        if key in me_ig:
            return me_name
        return friend_names.get(key) or first_name(display) or "Friend"

    stats = Counter()
    rows_out = []
    for thread_dir, files in find_threads(export_dir).items():
        stats["threads_in_export"] += 1
        data = [json.loads(f.read_text(encoding="utf-8")) for f in files]
        people = {fix_text(p.get("name")) for d in data for p in d.get("participants", [])}
        if not {normalize_name(p) for p in people} & elliot_ig:
            continue
        stats["threads_with_elliot"] += 1
        is_group = len(people) > 2
        conv_id = f"instagram:{thread_dir.name}"

        msgs = [m for d in data for m in d.get("messages", [])]
        for m in sorted(msgs, key=lambda m: m.get("timestamp_ms", 0)):  # export is newest-first
            stats["messages_in_elliot_threads"] += 1
            text = fix_text(m.get("content")).strip()
            media = media_of(m)
            if text and is_system_line(text):
                if not media:
                    stats["skipped_system_lines"] += 1
                    continue
                text = ""  # e.g. "X sent an attachment." + a shared reel: keep only the [link]/[photo]
            if not text and not media:
                stats["skipped_empty"] += 1
                continue

            sender = name_for(fix_text(m.get("sender_name", "")))
            is_elliot = sender == elliot_name
            stats["kept"] += 1
            stats["kept_from_elliot"] += is_elliot
            ts = datetime.fromtimestamp(m.get("timestamp_ms", 0) / 1000, tz=timezone.utc)
            rows_out.append({
                "source": "instagram",
                "conversation_id": conv_id,
                "is_group": is_group,
                "timestamp": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "sender": sender,
                "is_elliot": is_elliot,
                "text": scrub(text),
                "media": [kind for kind, _ in media],
                "attachments": [p for p in (resolve_uri(u, thread_dir) for _, u in media) if p],
            })

    rows_out.sort(key=lambda r: r["timestamp"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w") as f:
        for r in rows_out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    if rows_out:
        stats["first_message"] = rows_out[0]["timestamp"]
        stats["last_message"] = rows_out[-1]["timestamp"]
    return dict(stats)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export", type=Path, default=ROOT / "rawdata" / "instagram")
    ap.add_argument("--config", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "processed" / "messages" / "instagram.jsonl")
    args = ap.parse_args()
    if not args.export.exists():
        raise SystemExit(f"{args.export} not found. Unzip your Instagram export there first.")

    stats = ingest(args.export, load_config(args.config), args.out)
    for k, v in stats.items():
        print(f"  {k:28s} {v}")
    if not stats.get("threads_with_elliot"):
        print("\n!! No chats with Elliot found. Check elliot.instagram_names in config/people.yaml "
              "matches his name exactly as it appears in the export.")
    print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()
