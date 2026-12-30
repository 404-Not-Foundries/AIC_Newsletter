#!/usr/bin/env python3
"""
Post the weekly AI tools roundup to a GroupMe chat via the GroupMe Bot API.

Environment variables:
  GROUPME_BOT_ID   (required) Your GroupMe Bot ID from https://dev.groupme.com/bots
  NEWSLETTER_URL   (optional) Public URL where ai_newsletter.html is hosted (e.g. GitHub Pages)
  DATA_PATH        (optional) Path to tools.json (defaults to "tools.json")
"""

import json
import os
import datetime as dt
import sys
import time
import urllib.error
import urllib.request

GROUPME_POST_URL = "https://api.groupme.com/v3/bots/post"
MAX_GROUPME_CHARS = 950  # GroupMe bot messages max out at 1,000 characters


def load_edition(data_path: str, today: dt.date | None = None) -> dict:
    """Only post a successfully generated, current edition from tools.json."""
    with open(data_path, "r", encoding="utf-8") as f:
        edition = json.load(f)
    today = today or dt.datetime.now(dt.timezone.utc).date()
    if edition.get("updatedAt") != today.isoformat():
        raise ValueError("Refusing to post a stale newsletter edition.")
    tools = edition.get("tools")
    if not isinstance(tools, list) or not 5 <= len(tools) <= 8:
        raise ValueError("Edition must contain 5–8 tools.")
    if not isinstance(edition.get("issueLabel"), str) or not edition["issueLabel"].strip():
        raise ValueError("Missing edition label.")
    for tool in tools:
        if not isinstance(tool, dict) or not isinstance(tool.get("featured"), bool):
            raise ValueError("Invalid tool in edition.")
        if not all(isinstance(tool.get(field), str) and tool[field].strip()
                   for field in ("name", "oneLine", "pricingBadge", "url")):
            raise ValueError("Incomplete tool in edition.")
    return edition


def build_messages(tools: list[dict], newsletter_url: str = "") -> list[str]:
    """Build Message 1 (webpage link) + Message 2 (single compact newsletter under 1,000 chars)."""
    messages: list[str] = []

    if newsletter_url:
        messages.append(newsletter_url.strip())

    header = "📌 The Monday Drop — This Week's AI Launches"
    footer = "Full links & details in the deck above 👆"
    max_body = 980 - len(header) - len(footer) - 4

    # Try progressively tighter 1-line summary lengths so all tools fit in ONE message
    for max_line in (95, 75, 58, 42):
        lines = []
        for idx, tool in enumerate(tools, start=1):
            tag = "🔥 " if tool["featured"] else ""
            summary = tool["oneLine"].strip()
            if len(summary) > max_line:
                summary = summary[: max_line - 1].rstrip(" ,;:-") + "…"
            lines.append(f"{idx}. {tag}{tool['name']} ({tool['pricingBadge']}) — {summary}")
        body = "\n".join(lines)
        if len(body) <= max_body:
            messages.append(f"{header}\n\n{body}\n\n{footer}")
            return messages

    # Fallback if there are many tools: keep as many as fit cleanly in one message
    kept = []
    for idx, tool in enumerate(tools, start=1):
        tag = "🔥 " if tool["featured"] else ""
        summary = tool["oneLine"].strip()[:45].rstrip(" ,;:-") + "…"
        candidate = f"{idx}. {tag}{tool['name']} ({tool['pricingBadge']}) — {summary}"
        if len("\n".join(kept + [candidate])) <= max_body:
            kept.append(candidate)
    messages.append(f"{header}\n\n" + "\n".join(kept) + f"\n\n{footer}")
    return messages


def post_message(bot_id: str, text: str) -> None:
    """Send a single POST request to the GroupMe Bot API."""
    payload = json.dumps({"bot_id": bot_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(
        GROUPME_POST_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status not in (200, 201, 202):
                raise RuntimeError(f"Unexpected HTTP status: {resp.status}")
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GroupMe API error {err.code}: {body}") from err


def main() -> int:
    bot_id = os.environ.get("GROUPME_BOT_ID", "").strip()
    if not bot_id:
        print("Error: GROUPME_BOT_ID environment variable is not set.", file=sys.stderr)
        return 1

    newsletter_url = os.environ.get("NEWSLETTER_URL", "").strip()
    try:
        edition = load_edition(os.environ.get("DATA_PATH", "tools.json"))
    except (OSError, ValueError, TypeError, AttributeError) as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1

    messages = build_messages(edition["tools"], newsletter_url=newsletter_url)
    for i, msg in enumerate(messages, start=1):
        print(f"Posting part {i}/{len(messages)} ({len(msg)} chars)...")
        post_message(bot_id, msg)
        if i < len(messages):
            time.sleep(1.5)

    print("Successfully posted to GroupMe!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())