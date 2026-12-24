"""Optional local credential store for the desktop runner. Never used by the agent."""

import getpass
import os
from pathlib import Path
import re
import sys
import warnings


CONFIG = Path.home() / ".config" / "pick-two"
KEYS = {"NVIDIA_API_KEY": ("NVIDIA API key", "nvapi-"),
        "PICK_TWO_GITHUB_TOKEN": ("GitHub fine-grained token", "github_pat_")}


def credential(name: str) -> str:
    if name not in KEYS and not re.fullmatch(r"[A-Z0-9_]+_(?:API_KEY|TOKEN)", name):
        raise ValueError("Unknown credential")
    value = os.environ.get(name, "").strip()
    if value:
        return value
    path = CONFIG / name
    if not path.is_file():
        return ""
    if (CONFIG.is_symlink() or CONFIG.stat().st_uid != os.getuid() or CONFIG.stat().st_mode & 0o077
            or path.is_symlink() or path.stat().st_mode & 0o077 or path.stat().st_uid != os.getuid()):
        raise PermissionError(f"Check ownership and restrict {path} to the current user.")
    return path.read_text(encoding="utf-8").strip()


def setup() -> None:
    if sys.platform == "win32":
        raise SystemExit("Run setup in WSL (Ubuntu) so the store uses Linux file permissions.")
    if not sys.stdin.isatty():
        raise SystemExit("Run in an interactive terminal. Credentials must not be piped.")
    warnings.simplefilter("error", getpass.GetPassWarning)
    CONFIG.mkdir(parents=True, mode=0o700, exist_ok=True)
    if CONFIG.is_symlink() or CONFIG.stat().st_uid != os.getuid() or CONFIG.stat().st_mode & 0o077:
        raise PermissionError(f"Use a private directory owned by you at {CONFIG}.")
    print(f"Local storage in {CONFIG} (owner only, plain text). Input hidden. Enter skips a key.")
    for name, (label, prefix) in KEYS.items():
        value = getpass.getpass(f"{label}: ").strip()
        if not value:
            print("Unchanged.")
            continue
        if not value.startswith(prefix) or not value.isascii() or any(ch.isspace() for ch in value):
            print(f"Skipped. Expected a {prefix} key.")
            continue
        path = CONFIG / name
        if path.is_symlink() or (path.exists() and path.stat().st_mode & 0o077):
            raise PermissionError(f"Unsafe permissions on {path}")
        with os.fdopen(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "w") as f:
            f.write(value)
        print("Saved.")


if __name__ == "__main__":
    setup()
