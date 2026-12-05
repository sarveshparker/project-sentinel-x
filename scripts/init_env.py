#!/usr/bin/env python3
"""Create or complete your local .env with fresh random secrets, in one command:

    python3 scripts/init_env.py

- Copies .env.example to .env if .env does not exist yet.
- Fills OPERATOR_API_KEY, AGENT_TOKEN and CHAOS_TOKEN with new random values *only where they are empty*.
  Existing values are never changed, so running it again is safe.
- Never prints a secret. Shows only which keys it filled and their length.
- Sets .env to owner-only permissions (chmod 600).

Why the template stays empty: .env.example is committed to a public repository. A real key there would let anyone
sign in as the operator. The real values live only in your git-ignored .env (local) and in Render's Environment tab
(cloud). To print one when you need it:  grep OPERATOR_API_KEY .env
"""
from __future__ import annotations

import os
import re
import secrets
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / ".env.example"
GENERATED = ("OPERATOR_API_KEY", "AGENT_TOKEN", "CHAOS_TOKEN")


def fill(path: Path) -> list[str]:
    """Give every empty GENERATED key in `path` a new random value. Returns the names it filled."""
    lines = path.read_text().splitlines()
    filled: list[str] = []
    seen: set[str] = set()
    for i, line in enumerate(lines):
        m = re.fullmatch(r"\s*([A-Z_]+)\s*=\s*(.*)", line)
        if not m or m.group(1) not in GENERATED:
            continue
        name, value = m.group(1), m.group(2).strip().strip("\"'")
        seen.add(name)
        if not value:
            lines[i] = f"{name}={secrets.token_urlsafe(32)}"
            filled.append(name)
    for name in GENERATED:
        if name not in seen:  # an older .env without the key
            lines.append(f"{name}={secrets.token_urlsafe(32)}")
            filled.append(name)
    path.write_text("\n".join(lines) + "\n")
    return filled


def main() -> int:
    target = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / ".env"
    if target.resolve() == EXAMPLE.resolve():
        print("refusing to write secrets into .env.example (it is committed and public)", file=sys.stderr)
        return 1
    if not target.exists():
        shutil.copyfile(EXAMPLE, target)
        print(f"created {target.name} from .env.example")
    filled = fill(target)
    os.chmod(target, 0o600)
    if filled:
        print(f"filled {', '.join(filled)} in {target.name} (43-char random values; not shown)")
    else:
        print(f"{target.name} already has all secrets; nothing changed")
    print("Sign in on the dashboard with OPERATOR_API_KEY from this file. The agent and demo app read the rest.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
