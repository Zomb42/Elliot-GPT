"""Compare model replies with Elliot's REAL replies on the held-out test set.

Produces (all local, in outputs/):
  eval_<name>.json        every context, real reply, generated reply
  blind_test_<name>.html  a quiz page: for each context, which reply is the real Elliot?
and prints only summary statistics (no message text).

Run:
  # untrained model + 20 example texts in the prompt (the baseline to beat)
  .venv/bin/python -m text.evaluate --name baseline --fewshot 20
  # fine-tuned
  .venv/bin/python -m text.evaluate --name lora4b --adapter adapters/elliot-4b

Test LOSS (how surprised the model is by Elliot's real replies; lower = better):
  .venv/bin/mlx_lm.lora --model mlx-community/Qwen3-4B-Instruct-2507-4bit \
      --adapter-path adapters/elliot-4b --data data --test --mask-prompt
"""
from __future__ import annotations

import argparse
import html
import json
import random
import re
from pathlib import Path
from statistics import mean

from common.config import ROOT, load_config
from common.format import examples_block, split_reply
from common.model import DEFAULT_MODEL, ElliotModel

EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿\U0001F000-\U0001F2FF]")


def style_stats(replies: list[str]) -> dict:
    """Simple, interpretable texting-style numbers for a list of turns."""
    texts = [t for r in replies for t in split_reply(r)]
    if not texts:
        return {}
    return {
        "chars_per_turn": round(mean(len(r) for r in replies), 1),
        "texts_per_turn": round(mean(len(split_reply(r)) for r in replies), 2),
        "pct_turns_with_emoji": round(100 * mean(bool(EMOJI.search(r)) for r in replies), 1),
        "pct_texts_start_lowercase": round(100 * mean(t[0].islower() for t in texts), 1),
        "pct_texts_end_with_period": round(100 * mean(t.endswith(".") for t in texts), 1),
        "pct_turns_with_question": round(100 * mean("?" in r for r in replies), 1),
    }


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.open() if line.strip()]


def write_blind_test(rows: list[dict], path: Path, elliot: str) -> None:
    rng = random.Random(0)
    items = []
    for i, r in enumerate(rows):
        real_first = rng.random() < 0.5
        a, b = (r["real"], r["generated"]) if real_first else (r["generated"], r["real"])
        ctx = "".join(
            f"<div class='{m['role']}'>{html.escape(m['content']).replace(chr(10), '<br>')}</div>"
            for m in r["context"] if m["role"] != "system")
        items.append(f"""
<section data-answer="{'A' if real_first else 'B'}">
  <h3>#{i + 1}</h3><div class="ctx">{ctx}</div>
  <label><input type="radio" name="q{i}" value="A"> <b>A</b> <div class="reply">{html.escape(a).replace(chr(10), '<br>')}</div></label>
  <label><input type="radio" name="q{i}" value="B"> <b>B</b> <div class="reply">{html.escape(b).replace(chr(10), '<br>')}</div></label>
</section>""")
    path.write_text(f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Real {elliot} or AI?</title>
<style>body{{font:15px -apple-system,sans-serif;max-width:720px;margin:2rem auto;padding:0 1rem}}
section{{border:1px solid #ddd;border-radius:12px;padding:1rem;margin:1rem 0}}
.ctx div{{margin:.2rem 0;padding:.4rem .6rem;border-radius:10px;background:#f1f1f4}}
.ctx .assistant{{background:#efe6ff}} .reply{{display:inline-block;margin:.4rem 0;padding:.4rem .6rem;
border-radius:10px;background:#efe6ff}} label{{display:block}} button{{font-size:1rem;padding:.5rem 1rem}}</style></head>
<body><h1>Which reply is the real {elliot}?</h1>
<p>Purple bubbles in the context are {elliot}'s earlier texts. Pick A or B for each, then check.</p>
{''.join(items)}
<button onclick="let s=0,n=0;document.querySelectorAll('section').forEach(q=>{{const c=q.querySelector('input:checked');
if(c){{n++;if(c.value===q.dataset.answer)s++;}}}});alert(`You found the real {elliot} ${{s}}/${{n}} times. `+
`About 50% means you can't tell them apart.`)">Check answers</button></body></html>""")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", required=True, help="Label for this run, e.g. baseline or lora4b")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--adapter", type=Path)
    ap.add_argument("--fewshot", type=int, default=0, help="Add N random real Elliot texts to the prompt")
    ap.add_argument("-n", type=int, default=50, help="How many test examples to use")
    ap.add_argument("--data", type=Path, default=ROOT / "data")
    args = ap.parse_args()

    elliot = load_config()["elliot"]["name"]
    test = load_jsonl(args.data / "test.jsonl")
    random.Random(0).shuffle(test)
    test = test[:args.n]
    examples = None
    if args.fewshot:
        train_replies = [ex["messages"][-1]["content"] for ex in load_jsonl(args.data / "train.jsonl")]
        examples = random.Random(1).sample(train_replies, min(args.fewshot, len(train_replies)))

    model = ElliotModel(args.model, args.adapter)
    rows = []
    for i, ex in enumerate(test, 1):
        context, real = ex["messages"][:-1], ex["messages"][-1]["content"]
        if examples:
            context = [{**context[0], "content": context[0]["content"] + examples_block(elliot, examples)},
                       *context[1:]]
        rows.append({"context": context, "real": real, "generated": model.reply(context)})
        print(f"\r generated {i}/{len(test)}", end="", flush=True)
    print()

    out_dir = ROOT / "outputs"
    out_dir.mkdir(exist_ok=True)
    (out_dir / f"eval_{args.name}.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    write_blind_test(rows, out_dir / f"blind_test_{args.name}.html", elliot)

    real, gen = style_stats([r["real"] for r in rows]), style_stats([r["generated"] for r in rows])
    print(f"\n{'style statistic':28s} {'real ' + elliot:>14s} {'model':>10s}")
    for k in real:
        print(f"{k:28s} {real[k]:>14} {gen.get(k, '-'):>10}")
    print(f"\nSaved outputs/eval_{args.name}.json and outputs/blind_test_{args.name}.html")


if __name__ == "__main__":
    main()
