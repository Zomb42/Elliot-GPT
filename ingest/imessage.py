"""iMessage -> processed/messages/imessage.jsonl

Reads a COPY of the Mac's Messages database (~/Library/Messages/chat.db) and
keeps only conversations that Elliot is part of. Prints totals only.

Needs: System Settings -> Privacy & Security -> Full Disk Access for VS Code / Terminal.

Run:  .venv/bin/python -m ingest.imessage
      .venv/bin/python -m ingest.imessage --db path/to/chat.db   (a different copy, e.g. a test fixture)
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from common.config import ROOT, first_name, load_config, normalize_handle
from ingest.contacts import _copy_db, handles_for_names, load_contacts
from ingest.scrub import scrub

LIVE_DB = Path.home() / "Library" / "Messages" / "chat.db"
APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)
OBJECT_REPLACEMENT = "￼"  # invisible character iMessage puts where an attachment sits


def apple_time(value: int) -> str:
    """iMessage dates count from 2001-01-01: nanoseconds on modern Macs, seconds on old ones."""
    seconds = value / 1e9 if value > 1e11 else value
    return (APPLE_EPOCH + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


def decode_attributed_body(blob: bytes | None) -> str | None:
    """Pull the plain text out of the `attributedBody` column.

    Newer macOS often leaves `text` empty and stores the message inside this
    binary blob (an archived NSAttributedString). The text sits right after the
    class name "NSString", then 5 marker bytes, then a length, then the UTF-8 text.
    Length encoding: one byte, or 0x81 + 2 bytes, or 0x82 + 4 bytes (little-endian).
    """
    if not blob:
        return None
    start = blob.find(b"NSString")
    if start == -1:
        return None
    i = blob.find(b"+", start + len(b"NSString"))
    if i == -1 or i - start > 20:
        return None
    i += 1
    length = blob[i]
    i += 1
    if length == 0x81:
        length = int.from_bytes(blob[i:i + 2], "little")
        i += 2
    elif length == 0x82:
        length = int.from_bytes(blob[i:i + 4], "little")
        i += 4
    return blob[i:i + length].decode("utf-8", errors="replace")


def media_kind(mime: str | None, filename: str | None) -> str:
    mime = (mime or "").lower()
    name = (filename or "").lower()
    if mime == "image/gif" or name.endswith(".gif"):
        return "gif"
    if mime.startswith("image/") or name.endswith((".heic", ".jpg", ".jpeg", ".png")):
        return "photo"
    if mime.startswith("video/") or name.endswith((".mov", ".mp4")):
        return "video"
    if mime.startswith("audio/") or name.endswith((".caf", ".m4a", ".amr")):
        return "voice"
    if name.endswith(".pluginpayloadattachment"):
        return "link"  # rich link preview data; the URL itself is in the text
    return "file"


def columns(con: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in con.execute(f"PRAGMA table_info({table})")}


def ingest(db_path: Path, cfg: dict, out_path: Path, contacts: dict[str, str]) -> dict:
    settings = cfg["settings"]
    elliot_name, me_name = cfg["elliot"]["name"], cfg["me"]["name"]

    # --- Who is Elliot, and what is everyone else called? ---
    elliot_handles = {normalize_handle(h) for h in cfg["elliot"].get("imessage_handles") or []}
    elliot_handles |= handles_for_names(contacts, cfg["elliot"].get("contact_names") or [])
    elliot_handles.discard("")
    friend_names = {normalize_handle(k): v for k, v in cfg["friends"].items()}
    unknown_labels: dict[str, str] = {}

    def name_for(handle: str) -> str:
        key = normalize_handle(handle)
        if key in elliot_handles:
            return elliot_name
        if key in friend_names:
            return friend_names[key]
        if key in contacts:
            return first_name(contacts[key])
        if key not in unknown_labels:
            unknown_labels[key] = f"Friend {len(unknown_labels) + 1}"
        return unknown_labels[key]

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    msg_cols = columns(con, "message")

    # --- Which chats include Elliot? ---
    participants: dict[int, set[str]] = {}
    for row in con.execute("""SELECT chj.chat_id, h.id FROM chat_handle_join chj
                              JOIN handle h ON h.ROWID = chj.handle_id"""):
        participants.setdefault(row[0], set()).add(normalize_handle(row[1]))
    elliot_chats = {cid for cid, hs in participants.items() if hs & elliot_handles}

    # --- Attachments per message ---
    attachments: dict[int, list[tuple[str, str]]] = {}
    for row in con.execute("""SELECT maj.message_id, a.filename, a.mime_type, a.transfer_name
                              FROM message_attachment_join maj
                              JOIN attachment a ON a.ROWID = maj.attachment_id"""):
        path = row["filename"] or ""
        kind = media_kind(row["mime_type"], row["transfer_name"] or path)
        attachments.setdefault(row["message_id"], []).append((kind, path))

    optional = [c for c in ("attributedBody", "associated_message_type", "item_type") if c in msg_cols]
    query = f"""
        SELECT m.ROWID AS rowid, m.text, m.date, m.is_from_me, h.id AS handle,
               c.ROWID AS chat_id, c.guid AS chat_guid, c.style AS chat_style
               {''.join(', m.' + c for c in optional)}
        FROM message m
        JOIN chat_message_join cmj ON cmj.message_id = m.ROWID
        JOIN chat c ON c.ROWID = cmj.chat_id
        LEFT JOIN handle h ON h.ROWID = m.handle_id
        ORDER BY m.date
    """
    stats = Counter()
    rows_out = []
    for row in con.execute(query):
        stats["messages_in_database"] += 1
        if row["chat_id"] not in elliot_chats:
            continue
        stats["messages_in_elliot_chats"] += 1
        if "associated_message_type" in optional and (row["associated_message_type"] or 0) != 0:
            stats["skipped_reactions"] += 1  # tapbacks like "Loved 'lol'"
            continue
        if "item_type" in optional and (row["item_type"] or 0) != 0:
            stats["skipped_group_events"] += 1  # renames, people added/removed
            continue

        text = row["text"]
        if not text and "attributedBody" in optional and row["attributedBody"]:
            text = decode_attributed_body(row["attributedBody"])
            stats["decoded_attributed_body" if text else "failed_attributed_body"] += 1
        text = (text or "").replace(OBJECT_REPLACEMENT, "").strip()

        media = attachments.get(row["rowid"], [])
        if not text and not media:
            stats["skipped_empty"] += 1  # unsent messages, unreadable rows
            continue

        if row["is_from_me"]:
            sender = me_name
        elif row["handle"]:
            sender = name_for(row["handle"])
        else:
            stats["skipped_unknown_sender"] += 1
            continue

        is_elliot = sender == elliot_name and not row["is_from_me"]
        stats["kept"] += 1
        stats["kept_from_elliot"] += is_elliot
        rows_out.append({
            "source": "imessage",
            "conversation_id": f"imessage:{row['chat_guid']}",
            # chat.style 43 = group chat, 45 = one-on-one
            "is_group": row["chat_style"] == 43 or len(participants.get(row["chat_id"], ())) > 1,
            "timestamp": apple_time(row["date"]),
            "sender": sender,
            "is_elliot": is_elliot,
            "text": scrub(text),
            "media": [kind for kind, _ in media],
            "attachments": [str(Path(p).expanduser()) for _, p in media if p],
        })
    con.close()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w") as f:
        for r in rows_out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    stats["elliot_handles_found"] = len(elliot_handles)
    stats["conversations_with_elliot"] = len(elliot_chats)
    stats["unnamed_people"] = len(unknown_labels)
    if rows_out:
        stats["first_message"] = rows_out[0]["timestamp"]
        stats["last_message"] = rows_out[-1]["timestamp"]
    return dict(stats)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, help="Use this chat.db copy instead of the live Messages database")
    ap.add_argument("--config", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "processed" / "messages" / "imessage.jsonl")
    ap.add_argument("--no-contacts", action="store_true", help="Don't read names from Contacts")
    args = ap.parse_args()

    cfg = load_config(args.config)
    contacts = {} if (args.no_contacts or not cfg["settings"]["use_contacts"]) else load_contacts()

    if args.db:
        db = args.db
    else:
        # Copy the live database into rawdata/ first; we only ever read the copy.
        raw_dir = ROOT / "rawdata" / "imessage"
        raw_dir.mkdir(parents=True, exist_ok=True)
        try:
            db = _copy_db(LIVE_DB, raw_dir)
        except PermissionError:
            raise SystemExit(
                "Can't read ~/Library/Messages/chat.db. Give VS Code (or Terminal) Full Disk Access:\n"
                "System Settings -> Privacy & Security -> Full Disk Access, then restart it.")

    stats = ingest(db, cfg, args.out, contacts)
    print(f"Contacts loaded: {len(contacts)} handles")
    for k, v in stats.items():
        print(f"  {k:28s} {v}")
    if not stats.get("elliot_handles_found"):
        print("\n!! No handles for Elliot. Set elliot.contact_names or elliot.imessage_handles in config/people.yaml")
    print(f"\nWrote {args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out}")


if __name__ == "__main__":
    main()
