"""LinkedIn job search (public guest API, HTML cards).

LinkedIn posts are a different source: see linkedin_posts.py and linkedin_login.py.
"""
import html
import time
from collections.abc import Callable
from datetime import datetime, timezone

import requests

from brt import BRT
from http_proxy import scraper_proxies
from source_errors import describe_failure
from store import UNKNOWN_COMPANY, Source, Store

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

API_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"


def get_with_retry(url: str, params: dict, headers: dict, pause_left: int, *, retry_pauses: tuple[int, ...],
                   proxy: str | None = None) -> tuple[requests.Response, int]:
    """GET on the LinkedIn guest API retrying 429 with growing pauses, within the remaining pause budget."""
    resp = requests.get(url, params=params, headers=headers, timeout=15, proxies=scraper_proxies(proxy))
    for default_pause in retry_pauses:
        if resp.status_code != 429:
            break
        retry_after = resp.headers.get("Retry-After")
        if isinstance(retry_after, str) and retry_after.strip().isdecimal():
            pause = min(int(retry_after.strip()), max(retry_pauses))
        else:
            pause = default_pause
        if pause > pause_left:
            break
        print(f"   ⏳ LinkedIn pediu uma pausa, nova tentativa em {pause}s")
        time.sleep(pause)
        pause_left -= pause
        resp = requests.get(url, params=params, headers=headers, timeout=15, proxies=scraper_proxies(proxy))
    return resp, pause_left


def searched_today(db: Store, key: str, now: datetime) -> bool:
    """True when the daily search `key` already succeeded on the current Brasília day."""
    # brave_searches is a generic "key -> last search" table
    last = db.brave_searched_at(key)
    return last is not None and last.astimezone(BRT).date() == now.astimezone(BRT).date()


def build_message(filter_name: str, title: str, company: str, date: str, link: str) -> str:
    esc = lambda v: html.escape(str(v))  # noqa: E731
    return (
        f"🔷 <b>LINKEDIN — {filter_name}</b>\n\n"
        f"💼 <b>Vaga:</b> {esc(title)}\n"
        f"🏢 <b>Empresa:</b> {esc(company)}\n"
        f"📅 <b>Data:</b> {date}\n\n"
        f"🔗 <a href='{esc(link)}'>Aplicar no LinkedIn</a>"
    )


def search_jobs(db: Store, *, filters: list[dict], pages: int, retry_pauses: tuple[int, ...], page_interval: int,
                max_total_pause: int, user_agent: str, send: Callable,
                check: Callable[[str, str], tuple[bool, str]], errors: list[str] | None = None,
                proxy: str | None = None) -> None:
    """Run every filter and send the unseen jobs.

    filters: {"nome", "params", "diaria"?}; "diaria" is the database key of a filter that only runs
        until it succeeds once a day.
    pages: result pages read per filter, page_interval seconds apart.
    retry_pauses: pauses in seconds for the retries after a 429; max_total_pause caps their sum in one run.
    check: main.filtros_basicos(title, company) -> (blocked, reason).
    send: (db, link, title, company, date, message, source: Source) -> None; registers the job.
    errors: failed searches are appended here, as sentences ready for the Telegram alert.
    proxy: SOCKS/HTTP proxy URL for the requests (WARP on the VPS).
    """
    errors = [] if errors is None else errors
    headers = {"User-Agent": user_agent}

    pause_left = max_total_pause
    for job_filter in filters:
        name = job_filter["nome"]
        daily_key = job_filter.get("diaria")
        # UTC: the store only takes timezone-aware datetimes
        now = datetime.now(timezone.utc)
        if daily_key and searched_today(db, daily_key, now):
            print(f"\n⏳ {name}: já buscado hoje")
            continue
        print(f"\n   🔎 {name}...")
        failed = False
        for page in range(pages):
            params = job_filter["params"].copy()
            params["start"] = page * 10
            if page > 0:
                time.sleep(page_interval)
            try:
                resp, pause_left = get_with_retry(API_URL, params, headers, pause_left,
                                                  retry_pauses=retry_pauses, proxy=proxy)
                if resp.status_code != 200:
                    print(f"   🛑 HTTP {resp.status_code}")
                    errors.append(f"{name}: o LinkedIn recusou a busca ({resp.status_code}).")
                    failed = True
                    break

                cards = BeautifulSoup(resp.text, "html.parser").find_all("div", class_="base-card")

                if not cards:
                    print("   🔚 Nenhuma vaga ou resposta bloqueada.")
                    # An empty first page may be a disguised block: the daily search is not done
                    if daily_key and page == 0:
                        errors.append(f"{name}: o LinkedIn não mostrou nenhuma vaga. Tento de novo depois.")
                        failed = True
                    break

                for card in cards:
                    title_el = card.find(class_=lambda c: c and "title" in c)
                    company_el = card.find(class_=lambda c: c and "subtitle" in c)
                    link_el = card.find("a", href=True)
                    date_el = card.find("time")

                    title = title_el.get_text(strip=True) if title_el else "Título Indisponível"
                    company = company_el.get_text(strip=True) if company_el else UNKNOWN_COMPANY
                    link = link_el["href"].split("?")[0] if link_el else ""

                    if not link:
                        continue

                    try:
                        published = datetime.strptime(date_el.get("datetime", "") if date_el else "", "%Y-%m-%d")
                        date = published.strftime("%d/%m/%Y")
                    except Exception:
                        date = "Sem data"

                    blocked, reason = check(title, company)
                    if blocked:
                        print(f"   {reason}")
                        continue

                    if db.is_known(link):
                        continue

                    send(db, link, title, company, date, build_message(name, title, company, date, link),
                         Source.LINKEDIN)

            except Exception as e:
                print(f"   ⚠️  Erro: {e}")
                errors.append(describe_failure(name, e))
                failed = True
                break
        # Marked only on success: a refused search is tried again in the next round
        if daily_key and not failed:
            db.set_brave_searched_at(daily_key, now)
