"""Load config/people.yaml and helpers for matching people across sources."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "people.yaml"

DEFAULT_SETTINGS = {
    "use_contacts": True,
    "session_gap_hours": 2,
    "context_turns": 15,
    "max_context_chars": 4000,
    "valid_fraction": 0.10,
    "test_fraction": 0.10,
}


def load_config(path: str | Path | None = None) -> dict:
    path = Path(path) if path else DEFAULT_CONFIG
    if not path.exists():
        raise SystemExit(
            f"Missing {path}. Copy config/people.example.yaml to config/people.yaml and fill it in."
        )
    cfg = yaml.safe_load(path.read_text()) or {}
    cfg.setdefault("elliot", {})
    cfg.setdefault("me", {})
    cfg["friends"] = cfg.get("friends") or {}
    cfg["settings"] = {**DEFAULT_SETTINGS, **(cfg.get("settings") or {})}
    cfg["elliot"].setdefault("name", "Elliot")
    cfg["me"].setdefault("name", "Me")
    return cfg


def normalize_handle(handle: str | None) -> str:
    """Make phone numbers and emails comparable.

    Phone numbers keep only their last 10 digits, so "+1 (555) 123-4567" and
    "5551234567" match. Emails are lower-cased.
    """
    if not handle:
        return ""
    handle = handle.strip()
    if "@" in handle:
        return handle.lower()
    digits = re.sub(r"\D", "", handle)
    return digits[-10:] if len(digits) >= 10 else digits


def normalize_name(name: str | None) -> str:
    return " ".join((name or "").lower().split())


def first_name(full_name: str) -> str:
    parts = full_name.strip().split()
    return parts[0] if parts else full_name
