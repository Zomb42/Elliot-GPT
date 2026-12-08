"""The app must format a conversation exactly like the training data does."""
import yaml

from app import server
from common.config import DEFAULT_SETTINGS
from common.format import build_chat, build_turns
from tests.fake_data import TEST_CONFIG


def test_app_prompt_matches_training_format():
    cfg = yaml.safe_load(TEST_CONFIG)
    cfg["settings"] = {**DEFAULT_SETTINGS, **cfg["settings"]}
    server.STATE.clear()
    server.STATE["cfg"] = cfg  # demo mode: no model
    client = server.app.test_client()

    history = [{"sender": "Derick", "text": "yo"}, {"sender": "Derick", "text": "you up"},
               {"sender": "Elliot", "text": "ya", "is_elliot": True},
               {"sender": "Elliot", "text": "wassup", "is_elliot": True},
               {"sender": "Sam", "text": "food?"}]
    got = client.post("/api/prompt", json={"history": history, "platform": "instagram", "is_group": True}).json

    # Same conversation the way build_dataset.py would see it from processed messages.
    msgs = [{"sender": h["sender"], "is_elliot": h.get("is_elliot", False), "text": h["text"],
             "media": [], "timestamp": ""} for h in history]
    expected = build_chat(build_turns(msgs), elliot_name="Elliot", platform="instagram", is_group=True,
                          max_context_chars=cfg["settings"]["max_context_chars"])
    assert got["chat"] == expected
    assert [m["role"] for m in expected] == ["system", "user", "assistant", "user"]
    assert expected[2]["content"] == "ya\nwassup"

    reply = client.post("/api/chat", json={"history": history}).json
    assert reply["texts"]  # demo mode returns canned text
