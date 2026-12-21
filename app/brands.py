"""Per-brand configuration loaded from config/brands.yaml."""
from __future__ import annotations

from pathlib import Path

import yaml

from .agent.engine import ALL_ACTIONS, BrandConfig


class Brands:
    def __init__(self, raw: dict):
        self.raw = raw or {}
        self.default = self.raw.get("default", {}) or {}

    def get(self, name: str | None) -> BrandConfig:
        cfg = {**self.default, **(self.raw.get(name or "", {}) or {})}
        return BrandConfig(
            name=name or "default",
            tone=cfg.get("tone", "friendly"),
            allowed_actions=tuple(cfg.get("allowed_actions", ALL_ACTIONS)),
            languages=tuple(cfg.get("languages", ("en", "hinglish", "hi", "ta"))),
            ops_contact=str(cfg.get("ops_contact", "1800-123-4567")),
        )

    def all(self) -> dict:
        return {k: v for k, v in self.raw.items()}


def load_brands(path: str | Path) -> Brands:
    p = Path(path)
    if not p.exists():
        return Brands({})
    return Brands(yaml.safe_load(p.read_text(encoding="utf-8")) or {})
