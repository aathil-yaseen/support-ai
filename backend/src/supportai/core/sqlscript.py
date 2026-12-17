"""Run multi-statement SQL scripts in migrations (asyncpg accepts one statement per call)."""

from __future__ import annotations


def split_statements(script: str) -> list[str]:
    """Split on semicolons that are outside $$-quoted function bodies."""
    parts: list[str] = []
    current: list[str] = []
    in_dollar = False
    i = 0
    while i < len(script):
        if script.startswith("$$", i):
            in_dollar = not in_dollar
            current.append("$$")
            i += 2
            continue
        ch = script[i]
        if ch == ";" and not in_dollar:
            stmt = "".join(current).strip()
            if stmt:
                parts.append(stmt)
            current = []
        else:
            current.append(ch)
        i += 1
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def run_script(script: str) -> None:
    from alembic import op

    for stmt in split_statements(script):
        op.execute(stmt)
