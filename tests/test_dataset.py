import pytest
import yaml

from common.config import DEFAULT_SETTINGS
from common.format import build_chat, build_turns, split_reply
from text.build_dataset import build, sessions_of


@pytest.fixture
def cfg():
    from tests.fake_data import TEST_CONFIG
    c = yaml.safe_load(TEST_CONFIG)
    c["settings"] = {**DEFAULT_SETTINGS, **c["settings"]}
    return c


def msg(ts, sender, text, conv="c1", source="imessage", is_group=False, media=None):
    return {"source": source, "conversation_id": conv, "is_group": is_group, "timestamp": ts,
            "sender": sender, "is_elliot": sender == "Elliot", "text": text, "media": media or []}


def test_turns_merge_bursts_and_media():
    turns = build_turns([msg("2025-01-01T00:00:00Z", "Sam", "yo"),
                         msg("2025-01-01T00:00:05Z", "Elliot", "lol"),
                         msg("2025-01-01T00:00:06Z", "Elliot", "", media=["photo"]),
                         msg("2025-01-01T00:00:07Z", "Elliot", "wait")])
    assert [t["text"] for t in turns] == ["yo", "lol\n[photo]\nwait"]
    assert split_reply(turns[1]["text"]) == ["lol", "[photo]", "wait"]


def test_chat_format_group():
    turns = build_turns([msg("2025-01-01T00:00:00Z", "Elliot", "first"),   # leading Elliot turn dropped
                         msg("2025-01-01T00:00:01Z", "Sam", "a"),
                         msg("2025-01-01T00:00:02Z", "Jo", "b\nc")])
    chat = build_chat(turns, elliot_name="Elliot", platform="instagram", is_group=True, reply="ok")
    assert [m["role"] for m in chat] == ["system", "user", "assistant"]
    assert chat[1]["content"] == "Sam: a\nJo: b\nJo: c"
    assert "group chat on Instagram" in chat[0]["content"]


def test_sessions_split_on_gap():
    msgs = [msg("2025-01-01T00:00:00Z", "Sam", "a"), msg("2025-01-01T01:59:00Z", "Elliot", "b"),
            msg("2025-01-01T05:00:00Z", "Sam", "c")]
    assert [len(s) for s in sessions_of(msgs, 2)] == [2, 1]


def test_build_time_split_and_dedupe(cfg):
    msgs = []
    for day in range(1, 11):  # 10 sessions, one per day, each with one Elliot reply
        msgs += [msg(f"2025-01-{day:02d}T10:00:00Z", "Derick", f"q{day}"),
                 msg(f"2025-01-{day:02d}T10:01:00Z", "Elliot", f"a{day}")]
    msgs += [dict(msgs[0])]  # duplicate from a second export
    splits, report = build(msgs, cfg)
    assert report["duplicates_removed"] == 1
    assert report["examples"] == {"train": 6, "valid": 2, "test": 2}
    # Every test example is newer than every train example.
    assert max(e["_time"] for e in splits["train"]) < min(e["_time"] for e in splits["test"])
    assert splits["test"][-1]["messages"][-1] == {"role": "assistant", "content": "a10"}
