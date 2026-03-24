#!/usr/bin/env python3
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

import requests


URL_TEMPLATE = "https://downdetector.com/status/{slug}/"
DEFAULT_CACHE_TTL_SECONDS = 300
COOKIE_JAR_PATH = Path.home() / ".cache" / "downdetector-bypass" / "cookies.txt"
HTML_CACHE_PATH = Path.home() / ".cache" / "downdetector-bypass" / "embedded_stats"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "DNT": "1",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Cache-Control": "max-age=0",
    "Referer": "https://www.google.com/",
}


def ensure_cache_dirs():
    COOKIE_JAR_PATH.parent.mkdir(parents=True, exist_ok=True)
    HTML_CACHE_PATH.mkdir(parents=True, exist_ok=True)


def get_cache_file(slug: str) -> Path:
    return HTML_CACHE_PATH / f"{slug}.html"


def load_cached_html(slug: str, ttl_seconds: int):
    cache_file = get_cache_file(slug)
    if not cache_file.exists():
        return None

    age = time.time() - cache_file.stat().st_mtime
    if age > ttl_seconds:
        return None

    return cache_file.read_text()


def save_cached_html(slug: str, html: str):
    get_cache_file(slug).write_text(html)


def find_first(text: str, patterns, start: int = 0) -> int:
    for pattern in patterns:
        idx = text.find(pattern, start)
        if idx != -1:
            return idx
    return -1


def extract_company_block(html: str, slug: str) -> str:
    slug_idx = find_first(html, [f'"slug":"{slug}"', f'\\"slug\\":\\"{slug}\\"'])
    if slug_idx == -1:
        raise RuntimeError(f"Could not find embedded company payload for slug '{slug}'.")

    stats_idx = find_first(
        html,
        [
            '"stats":{"__typename":"CompanyStatsType"',
            '\\"stats\\":{\\"__typename\\":\\"CompanyStatsType\\"',
        ],
        slug_idx,
    )
    if stats_idx == -1:
        raise RuntimeError("Could not find embedded stats payload.")

    start = max(
        html.rfind('{"id":', 0, slug_idx),
        html.rfind('\\"id\\":', 0, slug_idx),
        html.rfind('{"__typename":"CompanyType"', 0, slug_idx),
        html.rfind('\\"__typename\\":\\"CompanyType\\"', 0, slug_idx),
    )
    if start == -1:
        start = html.rfind("{", 0, slug_idx)
    if start == -1:
        raise RuntimeError("Could not find start of embedded company object.")

    end = find_first(
        html,
        ['"feedback":', '\\"feedback\\":', '"comments":', '\\"comments\\":'],
        stats_idx,
    )
    if end == -1:
        end = find_first(
            html,
            [
                '"stats":{"__typename":"CompanyStatsType"',
                '\\"stats\\":{\\"__typename\\":\\"CompanyStatsType\\"',
            ],
            stats_idx,
        )
    if end == -1:
        raise RuntimeError("Could not locate end boundary for embedded company object.")

    return html[start:end]


def extract_status(block: str) -> str:
    match = re.search(
        r'"stats":\{"__typename":"CompanyStatsType".*?"status":"([^"]+)"',
        block,
    ) or re.search(
        r'\\"stats\\":\{\\"__typename\\":\\"CompanyStatsType\\".*?\\"status\\":\\"([^"]+)\\"',
        block,
    )
    if not match:
        raise RuntimeError("Could not extract embedded status.")
    return match.group(1)


def extract_data_points(block: str):
    idx = find_first(block, ['"dataPoints":[', '\\"dataPoints\\":['])
    if idx == -1:
        raise RuntimeError("Could not find embedded chart data points.")

    start = block.find("[", idx) + 1
    depth = 1
    i = start
    while i < len(block):
        ch = block[i]
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                raw = block[start:i]
                raw = raw.replace('\\"', '"')
                return json.loads(f"[{raw}]")
        i += 1

    raise RuntimeError("Could not parse embedded chart data points.")


def fetch_html(slug: str) -> str:
    url = URL_TEMPLATE.format(slug=slug)
    ensure_cache_dirs()

    cached = load_cached_html(slug, DEFAULT_CACHE_TTL_SECONDS)
    if cached:
        return cached

    curl_impersonate = shutil.which("curl-impersonate-chrome")
    if curl_impersonate:
        last_error = None
        for attempt in range(3):
            result = subprocess.run(
                [
                    curl_impersonate,
                    "-sL",
                    "--compressed",
                    "-A",
                    HEADERS["User-Agent"],
                    "-H",
                    f"Accept: {HEADERS['Accept']}",
                    "-H",
                    f"Accept-Language: {HEADERS['Accept-Language']}",
                    "-H",
                    f"Referer: {HEADERS['Referer']}",
                    "-H",
                    "Cache-Control: no-cache",
                    "-b",
                    str(COOKIE_JAR_PATH),
                    "-c",
                    str(COOKIE_JAR_PATH),
                    url,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode == 0 and result.stdout:
                html = result.stdout
                if "Just a moment..." not in html and "Performing security verification" not in html:
                    save_cached_html(slug, html)
                    return html
                last_error = RuntimeError("Cloudflare challenge page returned instead of the status page.")
            elif result.stderr.strip():
                last_error = RuntimeError(result.stderr.strip())
            time.sleep(2 * (attempt + 1))

    session = requests.Session()
    last_error = None if "last_error" not in locals() else last_error

    for attempt in range(3):
        try:
            response = session.get(url, headers=HEADERS, timeout=15)
            if response.status_code == 429:
                raise RuntimeError(f"Rate limited by Downdetector (HTTP 429), attempt {attempt + 1}/3.")
            response.raise_for_status()

            if (
                "Just a moment..." in response.text
                or response.headers.get("cf-mitigated") == "challenge"
            ):
                raise RuntimeError("Cloudflare challenge page returned instead of the status page.")

            save_cached_html(slug, response.text)
            return response.text
        except Exception as exc:
            last_error = exc
            time.sleep(3 * (attempt + 1))

    raise RuntimeError(f"Failed to fetch usable HTML from Downdetector: {last_error}")


def main():
    slug = sys.argv[1] if len(sys.argv) > 1 else "cloudflare"
    html = fetch_html(slug)
    block = extract_company_block(html, slug)
    status = extract_status(block)
    points = extract_data_points(block)
    if not points:
        raise RuntimeError("Embedded chart data was empty.")

    latest = points[-1]
    previous = points[-2] if len(points) > 1 else None

    print(json.dumps({
        "slug": slug,
        "status": status,
        "points_count": len(points),
        "latest": latest,
        "previous": previous,
    }, indent=2))


if __name__ == "__main__":
    main()
