"""Connectivity smoke test for the Honcho Memory integration.

Verifies your Honcho credentials and the exact SDK calls used by the Open WebUI
filter/tool BEFORE you wire them into Open WebUI.

Usage:
    pip install honcho-ai
    HONCHO_API_KEY=sk-... python integrations/honcho/smoke_test.py

Optional env vars:
    HONCHO_BASE_URL   (default https://api.honcho.dev)
    HONCHO_ENV        (default production)
    HONCHO_WORKSPACE  (default open-webui-smoketest)
"""

import os
import sys

try:
    from honcho import Honcho
except Exception as e:  # pragma: no cover
    print(f"Could not import honcho SDK: {e}\nRun: pip install honcho-ai")
    sys.exit(1)


def main() -> int:
    api_key = os.environ.get("HONCHO_API_KEY", "")
    if not api_key:
        print("Set HONCHO_API_KEY first.")
        return 1

    client = Honcho(
        workspace_id=os.environ.get("HONCHO_WORKSPACE", "open-webui-smoketest"),
        api_key=api_key,
        base_url=os.environ.get("HONCHO_BASE_URL", "https://api.honcho.dev"),
        environment=os.environ.get("HONCHO_ENV", "production"),
    )

    user = client.peer("smoketest-user")
    assistant = client.peer("assistant")
    session = client.session("smoketest-session")

    print("Adding peers + messages ...")
    session.add_peers([user, assistant])
    session.add_messages(
        [
            user.message("My dog's name is Rex and I live in Berlin."),
            assistant.message("Nice! I'll remember Rex and Berlin."),
        ]
    )
    print("  ok")

    print("Recalling via peer.chat (dialectic) ...")
    try:
        answer = user.chat("What is the user's dog's name?")
        print(f"  -> {answer}")
    except Exception as e:
        print(f"  peer.chat failed (may need a moment for the Deriver): {e}")

    print("Fetching session context ...")
    try:
        ctx = session.context(summary=True, tokens=1000)
        print(f"  -> {ctx}")
    except Exception as e:
        print(f"  context failed: {e}")

    print("Fetching peer representation (used by the filter for recall) ...")
    try:
        rep = user.representation(search_query="dog")
        print(f"  -> {rep}")
    except Exception as e:
        print(f"  representation failed (Deriver may need a moment): {e}")

    print("\nDone. If the calls above succeeded, the Valves are correct.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
