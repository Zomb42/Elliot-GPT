"""Load the base model (+ optional LoRA add-on) and generate Elliot's reply. Runs locally via MLX."""
from __future__ import annotations

import threading
from pathlib import Path

DEFAULT_MODEL = "mlx-community/Qwen3-4B-Instruct-2507-4bit"


class ElliotModel:
    def __init__(self, model: str = DEFAULT_MODEL, adapter: str | Path | None = None):
        from mlx_lm import load  # imported here so tests/--echo mode don't need MLX loaded

        self.model_name = model
        self.adapter = str(adapter) if adapter else None
        if self.adapter and not Path(self.adapter).exists():
            raise SystemExit(f"Adapter folder {self.adapter} not found. Train first (see README).")
        self.model, self.tokenizer = load(model, adapter_path=self.adapter)
        self._lock = threading.Lock()  # MLX generation is not safe to run twice at once

    def prompt_for(self, chat: list[dict]) -> str:
        """Exact text the model sees (chat template + "assistant, your turn")."""
        return self.tokenizer.apply_chat_template(chat, add_generation_prompt=True, tokenize=False)

    def reply(self, chat: list[dict], temp: float = 0.8, top_p: float = 0.95, max_tokens: int = 150) -> str:
        """`chat` ends with friends' message(s); returns Elliot's next turn (may be several lines)."""
        from mlx_lm import generate
        from mlx_lm.sample_utils import make_sampler

        with self._lock:
            return generate(self.model, self.tokenizer, prompt=self.prompt_for(chat),
                            max_tokens=max_tokens, sampler=make_sampler(temp=temp, top_p=top_p)).strip()
