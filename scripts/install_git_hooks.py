#!/usr/bin/env python3
"""Install local Git pre-commit hook enforcing public-repository boundaries."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MANAGED_MARKER = "# Managed by scripts/install_git_hooks.py"

PRE_COMMIT_TEMPLATE = f"""#!/usr/bin/env sh
{MANAGED_MARKER}
set -eu

PYTHON_BIN=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "import sys" >/dev/null 2>&1; then
    PYTHON_BIN="$cand"
    break
  fi
done

if [ -z "$PYTHON_BIN" ]; then
  echo "ERROR: working python3/python not found on PATH; cannot run public-boundary pre-commit checks." >&2
  exit 1
fi

"$PYTHON_BIN" scripts/check_repo_boundary.py --staged
"$PYTHON_BIN" scripts/validate_public.py
"""


def resolve_hooks_dir(repo_root: Path) -> Path:
    proc = subprocess.run(
        ["git", "rev-parse", "--git-path", "hooks"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        hooks_path = Path(proc.stdout.strip())
        if not hooks_path.is_absolute():
            hooks_path = (repo_root / hooks_path).resolve()
        return hooks_path
    git_dir = repo_root / ".git"
    if git_dir.is_dir():
        return git_dir / "hooks"
    raise FileNotFoundError(f"Not a Git repository: {repo_root}")


def install_pre_commit_hook(repo_root: Path, *, force: bool = False) -> Path:
    hooks_dir = resolve_hooks_dir(repo_root)
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_path = hooks_dir / "pre-commit"
    if hook_path.exists():
        existing = hook_path.read_text(encoding="utf-8", errors="replace")
        if MANAGED_MARKER not in existing and not force:
            raise FileExistsError(
                f"Existing unmanaged hook at {hook_path}; re-run with --force to overwrite."
            )
    hook_path.write_text(PRE_COMMIT_TEMPLATE, encoding="utf-8", newline="\n")
    if os.name != "nt":
        mode = hook_path.stat().st_mode
        hook_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return hook_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Git repository root")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing unmanaged pre-commit hook")
    args = parser.parse_args(argv)
    try:
        hook_path = install_pre_commit_hook(args.root.resolve(), force=args.force)
    except (OSError, FileExistsError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Installed pre-commit hook: {hook_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
