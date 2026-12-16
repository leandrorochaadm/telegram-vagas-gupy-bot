"""Brave Search API client shared by the sources that search the web.

Free plan: $5 credit per month (~1,000 queries): https://brave.com/search/api/
"""
import html
import re
import time
from collections.abc import Iterator

import requests

BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
RESULTS_PER_PAGE = 20  # Brave maximum
MAX_OFFSET = 9         # Brave accepts page offsets 0..9
REQUEST_INTERVAL = 1.1  # safety margin between queries (Search plan allows 50/s)


class BraveRefused(Exception):
    """Brave answered with an error status; str() is the reason ("código 429")."""


def strip_tags(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


def brave_pages(api_key: str, params: dict, pages: int) -> Iterator[list[dict]]:
    """Web results of each result page, while Brave has more of them.

    Raises BraveRefused on an error status, requests.RequestException when there is no answer
    and ValueError on a body that is not JSON (also a RequestException: catch it first).
    """
    headers = {"Accept": "application/json", "X-Subscription-Token": api_key}
    for offset in range(min(pages, MAX_OFFSET + 1)):
        try:
            resp = requests.get(BRAVE_URL, headers=headers, timeout=15,
                                params={**params, "count": RESULTS_PER_PAGE, "offset": offset})
        finally:
            # Always wait: the next request may come from the next filter, not the next page
            time.sleep(REQUEST_INTERVAL)
        if resp.status_code != 200:
            # 429 = monthly quota used up or too many requests
            print(f"   🛑 Brave HTTP {resp.status_code}: {resp.text[:120]}")
            raise BraveRefused(f"código {resp.status_code}")
        data = resp.json()
        yield data.get("web", {}).get("results", [])
        if not data.get("query", {}).get("more_results_available"):
            return
