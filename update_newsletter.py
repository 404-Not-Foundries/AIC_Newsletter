#!/usr/bin/env python3
"""
Fetch the past 8 days of AI & tech launches from public RSS/Atom feeds,
curate 5-8 notable tools with Gemini (Free Tier compatible),
and write the structured edition data to tools.json.

Environment variables:
  GEMINI_API_KEY   (required) Google AI Studio API key
  DATA_PATH        (optional) Path to JSON output (defaults to "tools.json")
"""

import datetime as dt
import email.utils
import html
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

GEMINI_MODELS = [
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-4-neon",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
]

RSS_FEEDS = [
    ("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("Google Blog AI", "https://blog.google/technology/ai/rss/"),
    ("OpenAI News", "https://openai.com/news/rss.xml"),
    ("Hugging Face Blog", "https://huggingface.co/blog/feed.xml"),
    ("The Verge AI", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
    ("VentureBeat AI", "https://venturebeat.com/category/ai/feed/"),
]

CATEGORY_META = {
    "coding": ("Coding & Models", "from-blue-500/20 to-indigo-500/20"),
    "images-video": ("Images & Worlds", "from-orange-500/20 to-rose-500/20"),
    "productivity": ("Productivity & Writing", "from-emerald-500/20 to-lime-500/20"),
}


def strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def parse_date(date_str: str) -> dt.datetime | None:
    if not date_str:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(date_str)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except Exception:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d"):
        try:
            clean = date_str.strip()
            if clean.endswith("Z"):
                clean = clean[:-1] + "+0000"
            parsed = dt.datetime.strptime(clean[:25], fmt)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
            return parsed.astimezone(dt.timezone.utc)
        except Exception:
            continue
    return None


def fetch_recent_items(days: int = 8) -> list[dict]:
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    items: list[dict] = []

    for source_name, feed_url in RSS_FEEDS:
        req = urllib.request.Request(
            feed_url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; AIC-Newsletter/1.0; +https://404-not-foundries.github.io/AIC_Newsletter/)",
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                xml_bytes = resp.read()
        except Exception as exc:
            print(f"Warning: skipping {source_name} ({exc})", file=sys.stderr)
            continue

        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError:
            continue

        entries = root.findall(".//item")
        is_atom = False
        if not entries:
            entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")
            is_atom = True

        for entry in entries[:20]:
            if is_atom:
                title_el = entry.find("{http://www.w3.org/2005/Atom}title")
                link_el = entry.find("{http://www.w3.org/2005/Atom}link")
                date_el = entry.find("{http://www.w3.org/2005/Atom}published")
                if date_el is None:
                    date_el = entry.find("{http://www.w3.org/2005/Atom}updated")
                desc_el = entry.find("{http://www.w3.org/2005/Atom}summary")
                if desc_el is None:
                    desc_el = entry.find("{http://www.w3.org/2005/Atom}content")
                link = link_el.attrib.get("href", "") if link_el is not None else ""
            else:
                title_el = entry.find("title")
                link_el = entry.find("link")
                date_el = entry.find("pubDate")
                desc_el = entry.find("description")
                link = (link_el.text or "").strip() if link_el is not None else ""

            title = strip_html(title_el.text if title_el is not None else "")
            summary = strip_html(desc_el.text if desc_el is not None else "")[:320]
            pub_raw = (date_el.text or "").strip() if date_el is not None else ""
            pub_dt = parse_date(pub_raw)

            if not pub_dt or pub_dt < cutoff or pub_dt > dt.datetime.now(dt.timezone.utc):
                continue
            if title and link.startswith("http"):
                items.append({
                    "source": source_name,
                    "title": title,
                    "date": pub_dt.strftime("%b %d, %Y") if pub_dt else "This week",
                    "summary": summary,
                    "url": link,
                })

    return items[:35]


def curate_with_gemini(api_key: str, feed_items: list[dict]) -> list[dict]:
    prompt = f"""You are curating a weekly AI & tech tools newsletter ("The Monday Drop").
From ONLY the verified articles below, select 6 to 8 of the most notable AI tools, apps, models, or major feature updates from this past week. Put the single most talked-about launch first (`featured: true`, all others `featured: false`).

Return ONLY valid JSON (no markdown fences) as a list of objects with these exact keys:
- "id": short lowercase kebab-case slug
- "name": concise product/model name
- "date": publication date string from the source (e.g. "Nov 23, 2026")
- "category": MUST be one of "coding", "images-video", or "productivity"
- "pricingTier": MUST be "free" (if free or free tier/beta exists) or "paid"
- "pricingBadge": short label like "Free", "Free & Paid", "Free Beta", "Paid", or "Paid API"
- "pricingDetail": 1-2 sentence accurate pricing/access summary based on the source (do not invent prices)
- "oneLine": crisp 1-sentence summary of what it does
- "usefulFor": short audience description (e.g. "Software engineers and QA teams")
- "url": exact URL copied verbatim from the source list below
- "highlight": 1 short sentence on why it matters

Articles:
{json.dumps(feed_items, indent=2)}
"""

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.2,
        },
    }

    data = None
    last_err = None
    body_bytes = json.dumps(payload).encode("utf-8")

    # Run up to 2 full passes across all models with exponential backoff to ride out 503 demand spikes
    for pass_num in range(1, 3):
        if pass_num > 1:
            cooldown = 35 + random.uniform(0, 10)
            print(f"All models busy on pass 1; waiting {cooldown:.1f}s before pass 2...", file=sys.stderr)
            time.sleep(cooldown)

        for model_name in GEMINI_MODELS:
            endpoint = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_name}:generateContent"
            )
            for attempt in range(1, 3):
                req = urllib.request.Request(
                    endpoint,
                    data=body_bytes,
                    headers={
                        "Content-Type": "application/json",
                        "x-goog-api-key": api_key,
                    },
                    method="POST",
                )
                try:
                    print(f"[Pass {pass_num}] Trying {model_name} (attempt {attempt})...")
                    with urllib.request.urlopen(req, timeout=90) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    break
                except urllib.error.HTTPError as err:
                    body = err.read().decode("utf-8", errors="replace")
                    last_err = RuntimeError(f"{model_name} HTTP {err.code}: {body}")
                    if err.code in (429, 500, 503, 504):
                        wait_s = (6 * attempt) + random.uniform(1, 4)
                        print(f"Transient {err.code} on {model_name}, retrying in {wait_s:.1f}s...", file=sys.stderr)
                        time.sleep(wait_s)
                        continue
                    if err.code in (400, 403, 404):
                        # Model unavailable on this key/tier; move immediately to next model
                        break
                    raise last_err from err
                except (TimeoutError, urllib.error.URLError, OSError) as err:
                    last_err = RuntimeError(f"{model_name} network/timeout error: {err}")
                    wait_s = (6 * attempt) + random.uniform(1, 4)
                    print(f"Timeout/network error on {model_name}, retrying in {wait_s:.1f}s...", file=sys.stderr)
                    time.sleep(wait_s)
                    continue
            if data is not None:
                break
        if data is not None:
            break

    if data is None:
        raise last_err or RuntimeError("All Gemini models failed.")

    raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
    curated = json.loads(raw_text)

    if not isinstance(curated, list) or len(curated) < 5:
        raise RuntimeError(f"Expected >= 5 curated tools, got {len(curated) if isinstance(curated, list) else type(curated)}")

    sources = {item["url"]: item for item in feed_items}
    seen_urls = set()
    seen_ids = set()
    cleaned = []
    for idx, t in enumerate(curated[:8]):
        cat = t.get("category", "productivity")
        if cat not in CATEGORY_META:
            cat = "productivity"
        cat_label, accent = CATEGORY_META[cat]
        url = t.get("url", "")
        slug = re.sub(r"[^a-z0-9-]", "-", str(t.get("id", f"tool-{idx+1}")).lower()).strip("-") or f"tool-{idx+1}"
        if url not in sources or url in seen_urls or slug in seen_ids:
            continue
        seen_urls.add(url)
        seen_ids.add(slug)
        cleaned.append({
            "id": slug,
            "name": str(t.get("name", "Untitled Tool")),
            "date": sources[url]["date"],
            "category": cat,
            "categoryLabel": cat_label,
            "accent": accent,
            "featured": not cleaned,
            "pricingTier": "free" if t.get("pricingTier") == "free" else "paid",
            "pricingBadge": str(t.get("pricingBadge", "Paid")),
            "pricingDetail": str(t.get("pricingDetail", "See official announcement for plan details.")),
            "oneLine": str(t.get("oneLine", "")),
            "usefulFor": str(t.get("usefulFor", "Builders and teams")),
            "url": url,
            "highlight": str(t.get("highlight", "")),
            "initialVotes": max(4, 14 - idx),
        })

    if len(cleaned) < 5:
        raise RuntimeError("Fewer than 5 verified tools remained after URL validation.")
    return cleaned


def write_tools_json(data_path: str, tools: list[dict], date_range_label: str, updated_at: str) -> None:
    payload = {
        "issueLabel": date_range_label,
        "updatedAt": updated_at,
        "tools": tools,
    }
    with open(data_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.write("\n")


def main() -> int:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("Error: GEMINI_API_KEY environment variable is not set.", file=sys.stderr)
        return 1

    data_path = os.environ.get("DATA_PATH", "tools.json")

    print("Fetching recent AI & tech articles from RSS feeds...")
    items = fetch_recent_items(days=8)
    print(f"Fetched {len(items)} recent items.")
    if len(items) < 5:
        print("Not enough recent items fetched; refusing to publish the existing issue.", file=sys.stderr)
        return 1

    print("Curating top launches with Gemini...")
    tools = curate_with_gemini(api_key, items)

    today = dt.datetime.now(dt.timezone.utc)
    week_ago = today - dt.timedelta(days=7)
    date_label = f"{week_ago.strftime('%b %d')}–{today.strftime('%b %d, %Y')}"

    write_tools_json(data_path, tools, date_label, today.strftime("%Y-%m-%d"))
    print(f"Updated {data_path} with {len(tools)} tools for {date_label}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
