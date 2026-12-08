"""Show a few random processed messages so YOU can sanity-check the ingest.

Run this in your own terminal. If Claude runs it, the messages are sent to
Anthropic, which breaks the "data stays local" rule.

Run:  .venv/bin/python -m ingest.peek               # 10 random messages from all sources
      .venv/bin/python -m ingest.peek -n 20 --elliot  # only Elliot's messages
"""
from __future__ import annotations

import argparse
import json
import random

from common.config import ROOT


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", type=int, default=10)
    ap.add_argument("--elliot", action="store_true", help="Only Elliot's messages")
    ap.add_argument("--source", choices=["imessage", "instagram"])
    args = ap.parse_args()

    rows = []
    for f in sorted((ROOT / "processed" / "messages").glob("*.jsonl")):
        rows += [json.loads(line) for line in f.open()]
    rows = [r for r in rows if (not args.elliot or r["is_elliot"])
            and (not args.source or r["source"] == args.source)]
    for r in sorted(random.sample(rows, min(args.n, len(rows))), key=lambda r: r["timestamp"]):
        media = f"  {r['media']}" if r["media"] else ""
        print(f"{r['timestamp']}  {r['source']:9s}  {r['sender']:>10s}: {r['text']}{media}")


if __name__ == "__main__":
    main()
