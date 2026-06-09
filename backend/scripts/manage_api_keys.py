"""Mint, list, and revoke API keys for the assistant API.

Run from the ``backend/`` directory so ``app`` is importable:

    .venv/bin/python -m scripts.manage_api_keys mint claude
    .venv/bin/python -m scripts.manage_api_keys list
    .venv/bin/python -m scripts.manage_api_keys revoke <key-id>

The minted plaintext key is printed once and never stored — copy it into the
MCP server config (KANBAN_API_KEY). Only its hash is kept in the database.
"""
from __future__ import annotations

import argparse
import sys

from app.auth import create_api_key, list_api_keys, revoke_api_key
from app.db import init_db


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage Kanban assistant API keys.")
    sub = parser.add_subparsers(dest="command", required=True)

    mint = sub.add_parser("mint", help="Create a new API key and print it once.")
    mint.add_argument("name", help="A label for the key, e.g. 'claude' or 'cowork'.")

    sub.add_parser("list", help="List existing keys (without the secret).")

    revoke = sub.add_parser("revoke", help="Revoke a key by id.")
    revoke.add_argument("id", help="The key id (from `list`).")

    args = parser.parse_args(argv)
    init_db()  # ensure the api_keys table exists

    if args.command == "mint":
        key_id, plaintext = create_api_key(args.name)
        print(f"Created API key {key_id!r} ({args.name!r}).")
        print("Copy this now — it will not be shown again:\n")
        print(f"    {plaintext}\n")
        return 0

    if args.command == "list":
        keys = list_api_keys()
        if not keys:
            print("No API keys.")
            return 0
        for k in keys:
            flag = " [REVOKED]" if k["revoked"] else ""
            last = k["last_used_at"] or "never"
            print(f"{k['id']}  {k['name']!r}  created={k['created_at']}  last_used={last}{flag}")
        return 0

    if args.command == "revoke":
        ok = revoke_api_key(args.id)
        print("Revoked." if ok else f"No key with id {args.id!r}.")
        return 0 if ok else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
