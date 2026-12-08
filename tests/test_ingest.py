import json

import pytest
import yaml

from common.config import DEFAULT_SETTINGS
from ingest import imessage, instagram
from ingest.contacts import load_contacts
from tests import fake_data


@pytest.fixture
def cfg():
    c = yaml.safe_load(fake_data.TEST_CONFIG)
    c["settings"] = {**DEFAULT_SETTINGS, **c["settings"]}
    return c


def read_jsonl(path):
    return [json.loads(line) for line in path.open()]


def test_attributed_body_decoding():
    assert imessage.decode_attributed_body(fake_data.attributed_body("hi 👋")) == "hi 👋"
    assert imessage.decode_attributed_body(fake_data.attributed_body(fake_data.LONG_TEXT)) == fake_data.LONG_TEXT
    assert imessage.decode_attributed_body(b"garbage") is None


def test_imessage(tmp_path, cfg):
    contacts = load_contacts(fake_data.make_addressbook(tmp_path / "ab"))
    db = fake_data.make_chat_db(tmp_path / "chat.db")
    out = tmp_path / "imessage.jsonl"
    stats = imessage.ingest(db, cfg, out, contacts)
    rows = read_jsonl(out)

    assert stats["conversations_with_elliot"] == 2          # the chat with "Mom" is excluded
    assert stats["skipped_reactions"] == 1
    assert stats["skipped_group_events"] == 1
    assert stats["decoded_attributed_body"] == 1
    assert all("honey" not in r["text"] for r in rows)
    assert [r["sender"] for r in rows] == ["Derick", "Elliot", "Elliot", "Elliot", "Sam", "Elliot", "Friend 1"]
    assert rows[2]["text"] == "omw 😂"
    assert rows[3]["text"] == fake_data.LONG_TEXT.strip()
    assert rows[4]["text"] == "call me at [phone]" and rows[4]["is_group"]
    assert rows[5]["media"] == ["photo"] and rows[5]["text"] == ""
    assert not rows[0]["is_elliot"] and rows[1]["is_elliot"]
    assert rows[0]["timestamp"] == "2025-03-01T20:00:00Z"


def test_instagram(tmp_path, cfg):
    export = fake_data.make_instagram_export(tmp_path / "ig")
    out = tmp_path / "instagram.jsonl"
    stats = instagram.ingest(export, cfg, out)
    rows = read_jsonl(out)

    assert stats["threads_in_export"] == 3 and stats["threads_with_elliot"] == 2
    assert stats["skipped_system_lines"] == 1                # "Liked a message"
    texts = [(r["sender"], r["text"], r["media"]) for r in rows]
    assert texts == [
        ("Derick", "did you see this — café vid", []),         # encoding fixed, oldest first
        ("Elliot", "bro 😂 that's crazy", []),
        ("Elliot", "", ["link"]),                               # shared reel
        ("Elliot", "", ["photo"]),
        ("Jordo", "gym?", []),                                  # name from config; message_2.json read
        ("Elliot", "nah", []),
    ]
    assert rows[3]["attachments"][0].endswith("photos/999.jpg")
    assert rows[-1]["is_group"] and not rows[0]["is_group"]
