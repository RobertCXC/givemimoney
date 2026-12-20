"""Extensible strategy registry for A-share and US stock screening."""

from __future__ import annotations

from backend.strategies.registry import (
    StrategySpec,
    get_strategy,
    list_strategies,
    register_strategy,
    resolve_strategies,
)

__all__ = [
    "StrategySpec",
    "get_strategy",
    "list_strategies",
    "register_strategy",
    "resolve_strategies",
]
