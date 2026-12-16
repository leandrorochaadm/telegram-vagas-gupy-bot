"""LinkedIn posts search through the Brave Search API.

LinkedIn's own content search requires a logged-in session, so posts are found
by searching the web for `site:linkedin.com/posts` restricted to the last 24h.
"""
import re
from datetime import datetime, timedelta, timezone

from brave import BraveRefused, brave_pages, strip_tags
from brt import BRT

MAX_AGE = timedelta(hours=24)

# Titles look like "Jane Doe on LinkedIn: text..." / "Jane Doe no LinkedIn: ..."
# or "text... | Jane Doe"
# Same post shows up as br.linkedin.com, pt.linkedin.com, linkedin.com...
_RE_POST_URL = re.compile(r"^https?://(?:[a-z]{2,3}\.)?linkedin\.com(/posts/[^?#]+?)/?(?:[?#].*)?$", re.IGNORECASE)
_RE_AUTHOR_PREFIX = re.compile(r"^(.+?)\s+(?:on|no|em)\s+LinkedIn\s*:", re.IGNORECASE)


def parse_author(title: str) -> str:
    match = _RE_AUTHOR_PREFIX.match(title)
    if match:
        return match.group(1).strip()
    if "|" in title:
        return title.rsplit("|", 1)[1].strip() or "Autor não informado"
    return "Autor não informado"


def parse_page_age(page_age: str | None) -> datetime | None:
    """Brave's page_age is ISO 8601 in UTC, usually without offset."""
    try:
        parsed = datetime.fromisoformat(page_age.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def parse_result(result: dict, now: datetime | None = None) -> dict | None:
    """Turn one Brave web result into a post dict, or None if it is not a recent post."""
    url_match = _RE_POST_URL.match(result.get("url") or "")
    if not url_match:
        return None
    # Canonical form keeps the db dedup working across subdomains
    link = "https://www.linkedin.com" + url_match.group(1)
    published = parse_page_age(result.get("page_age"))
    now = now or datetime.now(timezone.utc)
    # freshness=pd filters by Brave's crawl date, so an old post may still slip in
    if published and now - published > MAX_AGE:
        return None
    title = strip_tags(result.get("title", ""))
    return {
        "link": link,
        "author": parse_author(title),
        "text": f"{title} {strip_tags(result.get('description', ''))}".strip(),
        "date": (published or now).astimezone(BRT).strftime("%d/%m/%Y"),
    }


def build_query(query: str, excluded_terms: list[str] = ()) -> str:
    # site: and exclusions first, so an OR inside the query can't split them off one side
    return " ".join(["site:linkedin.com/posts", *(f"-{term}" for term in excluded_terms), query])


def search_posts(api_key: str, query: str, pages: int = 1, errors: list[str] | None = None,
                 excluded_terms: list[str] = ()) -> list[dict]:
    """Search LinkedIn posts from the past 24h matching `query`.

    `excluded_terms` go into the query as `-term`, so their posts don't take result slots.
    When Brave refuses a page, the reason ("código 429") is appended to `errors`.
    """
    params = {"q": build_query(query, excluded_terms), "freshness": "pd"}  # past day
    posts: list[dict] = []
    try:
        for results in brave_pages(api_key, params, pages):
            posts += [p for p in map(parse_result, results) if p]
    except BraveRefused as e:
        if errors is not None:
            errors.append(str(e))
    return posts
