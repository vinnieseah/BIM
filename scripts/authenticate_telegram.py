"""
Telegram MTProto Local Authentication Script.

Interactive local utility to authenticate Telethon session for BIM V3.0 ingestion.
Run locally in terminal:
    python scripts/authenticate_telegram.py
"""
from __future__ import annotations

import asyncio
import os
import sys

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.sessions import StringSession

load_dotenv()

API_ID = int(os.environ.get("TELEGRAM_API_ID", "0"))
API_HASH = os.environ.get("TELEGRAM_API_HASH", "").strip()
SESSION_FILE = "bim_telegram_session"


async def authenticate():
    if not API_ID or not API_HASH:
        print("ERROR: TELEGRAM_API_ID or TELEGRAM_API_HASH not set in .env")
        sys.exit(1)

    print("=" * 70)
    print("BIM V3.0 — Telegram MTProto Local Session Authentication")
    print("=" * 70)
    print(f"Using API_ID: {API_ID}")
    print(f"Session File: {SESSION_FILE}.session")

    client = TelegramClient(SESSION_FILE, API_ID, API_HASH)
    await client.connect()

    if await client.is_user_authorized():
        me = await client.get_me()
        print("\n[SUCCESS] Session is ALREADY genuinely authorized!")
        print(f"Logged in as: {me.first_name} (@{me.username or 'No username'}) [ID: {me.id}]")
    else:
        print("\n[AUTH REQUIRED] Session is not currently authorized.")
        print("Starting interactive login...")
        print("You will be prompted for your phone number (+65...) and the login code sent by Telegram.")
        print("-" * 70)

        # client.start prompts interactively for phone, code, and 2FA password if needed
        await client.start()

        me = await client.get_me()
        print("\n[SUCCESS] Authentication completed successfully!")
        print(f"Authorized as: {me.first_name} (@{me.username or 'No username'}) [ID: {me.id}]")

    # Verify MTProto access by testing entity resolution on CNA (@cnalatest)
    print("\nVerifying MTProto entity resolution...")
    try:
        cna_entity = await client.get_entity("cnalatest")
        print(f"  ✓ Resolved @cnalatest: '{cna_entity.title}' [ID: {cna_entity.id}]")
    except Exception as e:
        print(f"  ✗ Warning: Could not resolve @cnalatest: {e}")

    # Generate StringSession string as backup for .env
    string_client = TelegramClient(StringSession(), API_ID, API_HASH)
    # Extract string session
    from telethon.sessions import StringSession
    session_string = StringSession.save(client.session)

    print("\n" + "=" * 70)
    print("SESSION CREDENTIALS SAVED:")
    print(f"1. SQLite Session: {os.path.abspath(SESSION_FILE + '.session')}")
    print(f"2. StringSession (Optional for cloud / Docker deployment):")
    print("   Add to .env as:")
    print(f"   TELEGRAM_SESSION_STRING={session_string}")
    print("=" * 70)

    await client.disconnect()


if __name__ == "__main__":
    asyncio.run(authenticate())
