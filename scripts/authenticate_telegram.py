"""
BIM Telegram MTProto Authentication Utility.

Consolidated interactive and non-interactive authentication manager for BIM MTProto ingestion.
Modes:
1. Interactive (default):
   python scripts/authenticate_telegram.py
2. CLI / Automation:
   python scripts/authenticate_telegram.py status
   python scripts/authenticate_telegram.py request-code --phone +65XXXXXXXX
   python scripts/authenticate_telegram.py submit-code --code 12345 [--password 2FA_PASSWORD]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys

from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ENV_PATH = os.path.join(ROOT_DIR, ".env")
load_dotenv(ENV_PATH)

API_ID = int(os.environ.get("TELEGRAM_API_ID", "0"))
API_HASH = os.environ.get("TELEGRAM_API_HASH", "").strip()
SESSION_FILE = os.path.join(ROOT_DIR, "bim_telegram_session")
AUTH_STATE_FILE = os.path.join(ROOT_DIR, ".telegram_auth_state.json")


def _save_session_string_to_env(session_string: str) -> None:
    """Updates or appends TELEGRAM_SESSION_STRING in .env."""
    if not os.path.exists(ENV_PATH):
        return
    with open(ENV_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    if "TELEGRAM_SESSION_STRING=" in content:
        content = re.sub(
            r"TELEGRAM_SESSION_STRING=.*",
            f"TELEGRAM_SESSION_STRING={session_string}",
            content,
        )
    else:
        content += f"\nTELEGRAM_SESSION_STRING={session_string}\n"
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.write(content)


async def get_client() -> TelegramClient:
    """Initializes and connects Telethon client using local session file."""
    if not API_ID or not API_HASH:
        print(json.dumps({"status": "error", "message": "TELEGRAM_API_ID or TELEGRAM_API_HASH not set in .env"}))
        sys.exit(1)
    client = TelegramClient(SESSION_FILE, API_ID, API_HASH)
    await client.connect()
    return client


async def check_status() -> bool:
    """Checks if Telethon session is genuinely authorized."""
    client = await get_client()
    authorized = await client.is_user_authorized()
    result = {"authorized": authorized}
    if authorized:
        me = await client.get_me()
        result["user"] = {
            "id": me.id,
            "first_name": me.first_name,
            "username": me.username,
            "phone": me.phone,
        }
    await client.disconnect()
    print(json.dumps(result))
    return authorized


async def request_code(phone: str) -> None:
    """Sends login code request to phone number."""
    client = await get_client()
    if await client.is_user_authorized():
        me = await client.get_me()
        print(json.dumps({
            "status": "already_authorized",
            "message": f"Already logged in as {me.first_name} (@{me.username})",
        }))
        await client.disconnect()
        return

    res = await client.send_code_request(phone)
    state = {
        "phone": phone,
        "phone_code_hash": res.phone_code_hash,
    }
    with open(AUTH_STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f)

    print(json.dumps({
        "status": "code_sent",
        "phone": phone,
        "message": f"Login code sent to {phone} via Telegram. Run submit-code --code <code>"
    }))
    await client.disconnect()


async def submit_code(code: str, password: str | None = None) -> None:
    """Submits login code and optional 2FA password."""
    if not os.path.exists(AUTH_STATE_FILE):
        print(json.dumps({"status": "error", "message": "No pending auth request found. Run request-code first."}))
        sys.exit(1)

    with open(AUTH_STATE_FILE, "r", encoding="utf-8") as f:
        state = json.load(f)

    phone = state.get("phone")
    phone_code_hash = state.get("phone_code_hash")

    client = await get_client()
    try:
        if password:
            try:
                await client.sign_in(password=password)
            except Exception:
                if code:
                    await client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash)
                await client.sign_in(password=password)
        else:
            await client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash)
    except SessionPasswordNeededError:
        if not password:
            print(json.dumps({
                "status": "password_required",
                "message": "Two-factor authentication (2FA) password required. Re-run with --password <password>."
            }))
            await client.disconnect()
            return
        await client.sign_in(password=password)

    me = await client.get_me()
    session_string = StringSession.save(client.session)
    _save_session_string_to_env(session_string)

    if os.path.exists(AUTH_STATE_FILE):
        os.remove(AUTH_STATE_FILE)

    print(json.dumps({
        "status": "success",
        "message": f"Successfully authorized as {me.first_name} (@{me.username or 'No username'}) [ID: {me.id}]",
        "user_id": me.id,
        "first_name": me.first_name,
        "username": me.username,
        "session_string_saved": True
    }))
    await client.disconnect()


async def interactive_authenticate() -> None:
    """Interactive authentication flow with entity resolution check."""
    client = await get_client()
    print("=" * 70)
    print("BIM — Telegram MTProto Local Session Authentication")
    print("=" * 70)

    if await client.is_user_authorized():
        me = await client.get_me()
        print("\n[SUCCESS] Session is genuinely authorized!")
        print(f"Logged in as: {me.first_name} (@{me.username or 'No username'}) [ID: {me.id}]")
    else:
        print("\n[AUTH REQUIRED] Starting interactive login...")
        await client.start()
        me = await client.get_me()
        print("\n[SUCCESS] Authentication completed successfully!")
        print(f"Authorized as: {me.first_name} (@{me.username or 'No username'}) [ID: {me.id}]")

    print("\nVerifying MTProto entity resolution on CNA (@cnalatest)...")
    try:
        cna_entity = await client.get_entity("cnalatest")
        print(f"  ✓ Resolved @cnalatest: '{cna_entity.title}' [ID: {cna_entity.id}]")
    except Exception as e:
        print(f"  ✗ Warning: Could not resolve @cnalatest: {e}")

    session_string = StringSession.save(client.session)
    _save_session_string_to_env(session_string)

    print("\n" + "=" * 70)
    print("SESSION CREDENTIALS ACTIVE:")
    print(f"1. SQLite Session: {os.path.abspath(SESSION_FILE + '.session')}")
    print(f"2. StringSession saved to .env (TELEGRAM_SESSION_STRING)")
    print("=" * 70)

    await client.disconnect()


def main() -> None:
    parser = argparse.ArgumentParser(description="BIM Telegram MTProto Authentication Manager")
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("status", help="Check current authorization status (JSON output)")

    req_p = subparsers.add_parser("request-code", help="Request SMS/Telegram login code")
    req_p.add_argument("--phone", required=True, help="Phone number in international format (+65...)")

    sub_p = subparsers.add_parser("submit-code", help="Submit verification code and optional 2FA password")
    sub_p.add_argument("--code", required=False, default="", help="Telegram login verification code")
    sub_p.add_argument("--password", required=False, default=None, help="2FA password if enabled")

    args = parser.parse_args()

    if args.command == "status":
        asyncio.run(check_status())
    elif args.command == "request-code":
        asyncio.run(request_code(args.phone))
    elif args.command == "submit-code":
        asyncio.run(submit_code(args.code, args.password))
    else:
        asyncio.run(interactive_authenticate())


if __name__ == "__main__":
    main()
