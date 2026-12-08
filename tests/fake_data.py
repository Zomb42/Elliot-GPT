"""Builders for FAKE test data (no real messages). Used by the tests in this folder."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)

TEST_CONFIG = """
elliot:
  name: Elliot
  contact_names: ["Elliot Kim"]
  imessage_handles: []
  instagram_names: ["Elliot Kim"]
me:
  name: Derick
  instagram_names: ["Derick Shi"]
friends:
  "Jordan Park": Jordo
settings:
  session_gap_hours: 2
  context_turns: 15
  max_context_chars: 4000
  valid_fraction: 0.2
  test_fraction: 0.2
"""

LONG_TEXT = "this one is long on purpose " * 6  # > 127 bytes -> 2-byte length in attributedBody


def apple_ns(iso: str) -> int:
    dt = datetime.fromisoformat(iso).replace(tzinfo=timezone.utc)
    return int((dt - APPLE_EPOCH).total_seconds() * 1e9)


def attributed_body(text: str) -> bytes:
    """Mimic the archived-NSAttributedString blob macOS stores when `text` is empty."""
    data = text.encode("utf-8")
    length = bytes([len(data)]) if len(data) < 0x80 else b"\x81" + len(data).to_bytes(2, "little")
    return (b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00"
            b"\x84\x84\x08NSObject\x00\x85\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01+"
            + length + data + b"\x86\x84\x02iI\x01" + bytes([len(data) & 0x7F]) + b"\x92\x84\x84\x84")


def make_addressbook(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(root / "AddressBook-v22.abcddb")
    con.executescript("""
        CREATE TABLE ZABCDRECORD (Z_PK INTEGER PRIMARY KEY, ZFIRSTNAME TEXT, ZLASTNAME TEXT,
                                  ZNICKNAME TEXT, ZORGANIZATION TEXT);
        CREATE TABLE ZABCDPHONENUMBER (ZOWNER INTEGER, ZFULLNUMBER TEXT);
        CREATE TABLE ZABCDEMAILADDRESS (ZOWNER INTEGER, ZADDRESS TEXT);
        INSERT INTO ZABCDRECORD VALUES (1, 'Elliot', 'Kim', NULL, NULL), (2, 'Sam', 'Lee', NULL, NULL);
        INSERT INTO ZABCDPHONENUMBER VALUES (1, '(574) 555-1234');
        INSERT INTO ZABCDEMAILADDRESS VALUES (2, 'Sam@iCloud.com');
    """)
    con.commit()
    con.close()
    return root


def make_chat_db(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT);
        CREATE TABLE chat (ROWID INTEGER PRIMARY KEY, guid TEXT, style INTEGER, display_name TEXT);
        CREATE TABLE chat_handle_join (chat_id INTEGER, handle_id INTEGER);
        CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER);
        CREATE TABLE message (ROWID INTEGER PRIMARY KEY, text TEXT, attributedBody BLOB, date INTEGER,
                              is_from_me INTEGER, handle_id INTEGER, associated_message_type INTEGER,
                              item_type INTEGER);
        CREATE TABLE attachment (ROWID INTEGER PRIMARY KEY, filename TEXT, mime_type TEXT, transfer_name TEXT);
        CREATE TABLE message_attachment_join (message_id INTEGER, attachment_id INTEGER);
        INSERT INTO handle VALUES (1, '+15745551234'), (2, 'sam@icloud.com'), (3, '+13125550000'), (4, '+19998887777');
        INSERT INTO chat VALUES (1, 'iMessage;-;+15745551234', 45, NULL),
                                (2, 'iMessage;+;chat999', 43, 'the boys'),
                                (3, 'iMessage;-;+19998887777', 45, NULL);
        INSERT INTO chat_handle_join VALUES (1, 1), (2, 1), (2, 2), (2, 3), (3, 4);
        INSERT INTO attachment VALUES (1, '~/Library/Messages/Attachments/ab/IMG_0001.HEIC', 'image/heic', 'IMG_0001.HEIC');
        INSERT INTO message_attachment_join VALUES (7, 1);
    """)
    msgs = [
        # rowid, text, attributedBody, iso time, from_me, handle, assoc_type, item_type, chat
        (1, "yo you coming tonight", None, "2025-03-01T20:00:00", 1, 0, 0, 0, 1),
        (2, "ya", None, "2025-03-01T20:01:00", 0, 1, 0, 0, 1),
        (3, "omw 😂", None, "2025-03-01T20:01:30", 0, 1, 0, 0, 1),
        (4, None, None, "2025-03-01T20:02:00", 1, 0, 2000, 0, 1),            # tapback -> dropped
        (5, None, attributed_body(LONG_TEXT), "2025-03-01T20:03:00", 0, 1, 0, 0, 1),  # text only in blob
        (6, "call me at 574-555-9876", None, "2025-03-02T18:00:00", 0, 2, 0, 0, 2),  # Sam, group
        (7, "￼", None, "2025-03-02T18:00:30", 0, 1, 0, 0, 2),            # Elliot sends a photo
        (8, None, None, "2025-03-02T18:01:00", 0, 3, 0, 1, 2),                # group event -> dropped
        (9, "who is this", None, "2025-03-02T18:02:00", 0, 3, 0, 0, 2),       # unknown person
        (10, "hi honey", None, "2025-03-02T19:00:00", 0, 4, 0, 0, 3),         # not an Elliot chat
    ]
    for rowid, text, body, iso, from_me, handle, assoc, item, chat in msgs:
        con.execute("INSERT INTO message VALUES (?,?,?,?,?,?,?,?)",
                    (rowid, text, body, apple_ns(iso), from_me, handle, assoc, item))
        con.execute("INSERT INTO chat_message_join VALUES (?,?)", (chat, rowid))
    con.commit()
    con.close()
    return path


def _mojibake(s: str) -> str:
    """Encode text the broken way Instagram's export does."""
    return s.encode("utf-8").decode("latin-1")


def _ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp() * 1000)


def make_instagram_export(root: Path) -> Path:
    inbox = root / "your_instagram_activity" / "messages" / "inbox"
    dm = inbox / "elliotkim_123"
    (dm / "photos").mkdir(parents=True, exist_ok=True)
    (dm / "photos" / "999.jpg").write_bytes(b"fake")
    photo_uri = "your_instagram_activity/messages/inbox/elliotkim_123/photos/999.jpg"
    dm_json = {
        "participants": [{"name": "Elliot Kim"}, {"name": "Derick Shi"}],
        "messages": [  # newest first, like the real export
            {"sender_name": "Elliot Kim", "timestamp_ms": _ms("2025-04-01T12:05:00"),
             "photos": [{"uri": photo_uri}]},
            {"sender_name": "Elliot Kim", "timestamp_ms": _ms("2025-04-01T12:04:00"),
             "content": "Elliot Kim sent an attachment.", "share": {"link": "https://instagram.com/reel/x"}},
            {"sender_name": "Derick Shi", "timestamp_ms": _ms("2025-04-01T12:03:00"), "content": "Liked a message"},
            {"sender_name": "Elliot Kim", "timestamp_ms": _ms("2025-04-01T12:02:00"),
             "content": _mojibake("bro 😂 that's crazy")},
            {"sender_name": "Derick Shi", "timestamp_ms": _ms("2025-04-01T12:01:00"),
             "content": _mojibake("did you see this — café vid")},
        ],
    }
    (dm / "message_1.json").write_text(json.dumps(dm_json))

    group = inbox / "groupchat_456"
    group.mkdir(parents=True, exist_ok=True)
    people = [{"name": n} for n in ("Elliot Kim", "Derick Shi", "Jordan Park")]
    (group / "message_1.json").write_text(json.dumps({"participants": people, "messages": [
        {"sender_name": "Elliot Kim", "timestamp_ms": _ms("2025-05-01T09:01:00"), "content": "nah"},
    ]}))
    (group / "message_2.json").write_text(json.dumps({"participants": people, "messages": [
        {"sender_name": "Jordan Park", "timestamp_ms": _ms("2025-05-01T09:00:00"), "content": "gym?"},
    ]}))

    other = inbox / "randomperson_789"
    other.mkdir(parents=True, exist_ok=True)
    (other / "message_1.json").write_text(json.dumps({
        "participants": [{"name": "Random Person"}, {"name": "Derick Shi"}],
        "messages": [{"sender_name": "Random Person", "timestamp_ms": _ms("2025-04-02T00:00:00"),
                      "content": "not about elliot"}]}))
    return root
