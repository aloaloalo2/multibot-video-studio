#!/usr/bin/env python3
"""Move the service keys an older studio kept in the macOS Keychain into `service-keys.json` (credentials.KeyFile), all
at once, through Apple's own `security` (its «Always Allow» given before opens them without a window). The studio does
the same by itself on a key's first read, but only when macOS gives it without a window; this is for a Mac where it
would not. The Keychain items stay where they were. Prints the services moved, never a key.

    python3 tools/keys_from_keychain.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import credentials  # noqa: E402
import store  # noqa: E402


def main() -> int:
    if sys.platform != "darwin":
        print("Лише для Mac.")
        return 0
    keychain = credentials.MacKeychain()
    keys = credentials.KeyFile()
    custom = store.read_json(credentials.metadata_path(), []) or []
    services = [credentials.service_name(item["id"]) for item in credentials.DEFAULTS + custom]
    moved = []
    for service in services:
        if keys._load().get(service) or keychain.configured(service) is not True:
            continue
        try:
            secret = keychain.read(service, interactive=True)
        except RuntimeError as error:
            print(f"{service}: {error}")
            continue
        keys.save(service, secret)
        moved.append(service)
    print("Перенесено:", ", ".join(moved) if moved else "нічого")
    return 0


if __name__ == "__main__":
    sys.exit(main())
