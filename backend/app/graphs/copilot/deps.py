"""Tipos compartidos por las tools del copiloto (búsquedas y ACM).

Viven aparte para que cada grupo de tools los importe sin importarse entre sí.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

SearchLauncher = Callable[[str], Awaitable[str]]


@dataclass(frozen=True)
class CopilotDeps:
    supabase: Any
    launch_search: SearchLauncher


@dataclass(frozen=True)
class ToolResult:
    content: dict[str, Any]
    is_error: bool = False


def error(message: str) -> ToolResult:
    return ToolResult({'error': message}, is_error=True)


Handler = Callable[[dict[str, Any], CopilotDeps], Awaitable[ToolResult]]
