"""processed/messages/*.jsonl -> data/{train,valid,test}.jsonl (+ data/report.json)

Steps (why each one matters is in NOTES.md):
  1. Remove duplicate messages (same second, sender, text) seen in more than one export.
  2. Split each conversation into sessions wherever nobody texted for `session_gap_hours`.
  3. Merge back-to-back messages from one person into a turn.
  4. Every Elliot turn becomes one example: the earlier turns of the session as
     context, Elliot's turn as the answer to learn.
  5. Split by TIME, whole sessions at a time: oldest sessions -> train, then
     valid, newest -> test. No session is split across sets.

Prints totals only.

Run:  .venv/bin/python -m text.build_dataset
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean

from common.config import ROOT, load_config
from common.format import build_chat, build_turns


def parse_ts(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")


def load_messages(folder: Path) -> list[dict]:
    rows = []
    for f in sorted(folder.glob("*.jsonl")):
        rows += [json.loads(line) for line in f.open() if line.strip()]
    return rows


def dedupe(messages: list[dict]) -> tuple[list[dict], int]:
    seen, out = set(), []
    for m in messages:
        key = (m["timestamp"][:19], m["sender"], m["text"], tuple(m.get("media") or []))
        if key in seen:
            continue
        seen.add(key)
        out.append(m)
    return out, len(messages) - len(out)


def sessions_of(messages: list[dict], gap_hours: float) -> list[list[dict]]:
    """Split one conversation (sorted by time) wherever the silence exceeds gap_hours."""
    sessions: list[list[dict]] = []
    last = None
    for m in messages:
        t = parse_ts(m["timestamp"])
        if last is None or (t - last).total_seconds() > gap_hours * 3600:
            sessions.append([])
        sessions[-1].append(m)
        last = t
    return sessions


def build(messages: list[dict], cfg: dict) -> tuple[dict[str, list[dict]], dict]:
    s = cfg["settings"]
    elliot = cfg["elliot"]["name"]
    report: dict = {"messages_by_source": Counter(), "elliot_messages_by_source": Counter()}
    for m in messages:
        report["messages_by_source"][m["source"]] += 1
        report["elliot_messages_by_source"][m["source"]] += m["is_elliot"]

    messages, report["duplicates_removed"] = dedupe(messages)

    by_conv: dict[str, list[dict]] = defaultdict(list)
    for m in messages:
        by_conv[m["conversation_id"]].append(m)

    # Each session -> (start time, [examples])
    sessions = []
    counts = Counter()
    elliot_turns = []
    for conv_id, msgs in by_conv.items():
        msgs.sort(key=lambda m: m["timestamp"])
        platform, is_group = msgs[0]["source"], any(m["is_group"] for m in msgs)
        for session in sessions_of(msgs, s["session_gap_hours"]):
            counts["sessions"] += 1
            turns = build_turns(session)
            counts["turns"] += len(turns)
            examples = []
            for i, turn in enumerate(turns):
                if not turn["is_elliot"]:
                    continue
                elliot_turns.append(turn["text"])
                context = turns[max(0, i - s["context_turns"]):i]
                chat = build_chat(context, elliot_name=elliot, platform=platform, is_group=is_group,
                                  reply=turn["text"], max_context_chars=s["max_context_chars"])
                if not any(m["role"] == "user" for m in chat):
                    counts["elliot_turns_without_context"] += 1  # he started the conversation
                    continue
                examples.append({"messages": chat, "_time": turn["start"], "_conv": conv_id})
            if examples:
                sessions.append((session[0]["timestamp"], examples))

    # Split by time, whole sessions at a time.
    sessions.sort(key=lambda x: x[0])
    total = sum(len(ex) for _, ex in sessions)
    n_test, n_valid = round(total * s["test_fraction"]), round(total * s["valid_fraction"])
    train_cut, valid_cut = total - n_test - n_valid, total - n_test
    splits: dict[str, list[dict]] = {"train": [], "valid": [], "test": []}
    seen = 0
    for _, examples in sessions:
        name = "train" if seen < train_cut else "valid" if seen < valid_cut else "test"
        splits[name] += examples
        seen += len(examples)

    report.update({
        "conversations": len(by_conv),
        "sessions": counts["sessions"],
        "turns": counts["turns"],
        "elliot_turns": len(elliot_turns),
        "elliot_turns_without_context": counts["elliot_turns_without_context"],
        "avg_elliot_turn_chars": round(mean(len(t) for t in elliot_turns), 1) if elliot_turns else 0,
        "avg_texts_per_elliot_turn": round(mean(t.count("\n") + 1 for t in elliot_turns), 2) if elliot_turns else 0,
        "examples": {k: len(v) for k, v in splits.items()},
        "date_ranges": {k: [v[0]["_time"], v[-1]["_time"]] if v else None for k, v in splits.items()},
        "max_example_chars": max((sum(len(m["content"]) for m in ex["messages"])
                                  for v in splits.values() for ex in v), default=0),
    })
    report["messages_by_source"] = dict(report["messages_by_source"])
    report["elliot_messages_by_source"] = dict(report["elliot_messages_by_source"])
    return splits, report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path)
    ap.add_argument("--messages", type=Path, default=ROOT / "processed" / "messages")
    ap.add_argument("--out", type=Path, default=ROOT / "data")
    args = ap.parse_args()

    cfg = load_config(args.config)
    messages = load_messages(args.messages)
    if not messages:
        raise SystemExit(f"No messages in {args.messages}. Run ingest.imessage / ingest.instagram first.")
    splits, report = build(messages, cfg)

    args.out.mkdir(parents=True, exist_ok=True)
    for name, examples in splits.items():
        with (args.out / f"{name}.jsonl").open("w") as f:
            for ex in examples:
                f.write(json.dumps({"messages": ex["messages"]}, ensure_ascii=False) + "\n")
    (args.out / "report.json").write_text(json.dumps(report, indent=2))

    print(json.dumps(report, indent=2))
    n = report["elliot_turns"]
    verdict = ("small: expect a rough imitation" if n < 2000 else
               "usable" if n < 10000 else "great")
    print(f"\nElliot turns: {n} ({verdict}).  Wrote {args.out}/train|valid|test.jsonl")
    if not splits["valid"] or not splits["test"]:
        print("!! valid or test is empty: need more data before training.")


if __name__ == "__main__":
    main()
