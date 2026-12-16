"""Sólides job search (public Next.js page vagas.solides.com.br)."""
import html
import json
import re
import time
from collections.abc import Callable
from datetime import datetime, timedelta

import requests

from brt import BRT
from http_proxy import scraper_proxies
from source_errors import SourceError, describe_failure
from store import UNKNOWN_COMPANY, Source, Store

SEARCH_URL = "https://vagas.solides.com.br/vagas"
INITIAL_DATA_KEY = '"initialData":'


def parse_flight(page_html: str) -> str:
    """Join the self.__next_f.push(...) blocks of the Next.js page into one text."""
    parts = []
    for block in re.findall(r"self\.__next_f\.push\((\[.*?\])\)</script>", page_html, re.S):
        try:
            item = json.loads(block)
        except ValueError:
            continue
        if len(item) > 1 and isinstance(item[1], str):
            parts.append(item[1])
    return "".join(parts)


def parse_texts(flight: str) -> dict[str, str]:
    """Map id -> text of the "<id>:T<size>,<text>" rows of the RSC payload.

    Those rows do not end in a newline: the size (hex, in UTF-8 bytes) is the only
    safe way to know where the text ends.
    """
    data = flight.encode("utf-8")
    texts, pos = {}, 0
    # The id may be empty (e.g. ":HL[...]", preload hints)
    row_pattern = re.compile(rb"([0-9a-f]*):(T([0-9a-f]+),)?")
    while pos < len(data):
        m = row_pattern.match(data, pos)
        if m and m.group(2):
            end = m.end() + int(m.group(3), 16)
            texts[m.group(1).decode()] = data[m.end():end].decode("utf-8", errors="ignore")
            pos = end
        else:
            end = data.find(b"\n", pos)
            pos = len(data) if end == -1 else end + 1
    return texts


def fetch_page(path: str, page: int, headers: dict, *, retry_pause: int,
               proxy: str | None = None) -> tuple[list[dict], int, dict[str, str]]:
    """(jobs, total_pages, texts) read from the public Sólides page."""
    url = f"{SEARCH_URL}/{path}"
    for attempt in range(2):
        resp = requests.get(url, headers=headers, params={"page": page}, timeout=20,
                            proxies=scraper_proxies(proxy))
        if resp.status_code != 200:
            raise SourceError(f"o site recusou a busca ({resp.status_code})")
        flight = parse_flight(resp.text)
        start = flight.find(INITIAL_DATA_KEY)
        if start != -1:
            break
        if attempt == 0:
            time.sleep(retry_pause)
    else:
        # initialData is still missing after the retry: the page layout changed
        m = re.search(r"<title[^>]*>(.*?)</title>", resp.text, re.S | re.I)
        page_title = re.sub(r"\s+", " ", m.group(1)).strip()[:100] if m else ""
        page_title = page_title or "(sem título)"
        has_push = "sim" if "self.__next_f.push" in resp.text else "não"
        print(f"   🔍 Solides sem initialData: HTTP {resp.status_code}, {len(resp.text)} caracteres, "
              f"título: {page_title}, self.__next_f.push: {has_push}")
        raise SourceError("a página mudou de formato e o bot não conseguiu ler as vagas")
    data, _ = json.JSONDecoder().raw_decode(flight, start + len(INITIAL_DATA_KEY))
    return data.get("data", []), data.get("totalPages", 1), parse_texts(flight)


def build_message(filter_name: str, title: str, company: str, location: str, workplace: str, date: str,
                  link: str) -> str:
    esc = lambda v: html.escape(str(v))  # noqa: E731
    return (
        f"🟢 <b>SOLIDES — {filter_name}</b>\n\n"
        f"💼 <b>Vaga:</b> {esc(title)}\n"
        f"🏢 <b>Empresa:</b> {esc(company)}\n"
        f"📍 <b>Local:</b> {esc(location)}\n"
        f"💻 <b>Modelo:</b> {esc(workplace)}\n"
        f"📅 <b>Data:</b> {esc(date)}\n\n"
        f"🔗 <a href='{esc(link)}'>Aplicar na Solides</a>"
    )


def search_jobs(db: Store, *, filters: list[dict], max_age_days: int, retry_pause: int, user_agent: str,
                send: Callable, check: Callable[[str, str], tuple[bool, str]],
                errors: list[str] | None = None, proxy: str | None = None) -> None:
    """Run every filter and send the unseen jobs published in the last max_age_days.

    filters: {"nome", "caminho"}; "caminho" is "<workplace>/<term>" in the page URL.
    retry_pause: seconds before repeating a page that came without the job list.
    check: main.filtros_basicos(title, company) -> (blocked, reason).
    send: (db, link, title, company, date, message, source: Source) -> None; registers the job.
    errors: failed searches are appended here, as sentences ready for the Telegram alert.
    proxy: SOCKS/HTTP proxy URL for the requests (WARP on the VPS).
    """
    errors = [] if errors is None else errors
    headers = {"User-Agent": user_agent}

    for job_filter in filters:
        name = job_filter["nome"]
        print(f"\n   🔎 {name}...")

        for page in range(1, 10):
            try:
                jobs, total_pages, _ = fetch_page(job_filter["caminho"], page, headers,
                                                  retry_pause=retry_pause, proxy=proxy)

                if not jobs:
                    print("   🔚 Sem mais vagas.")
                    break

                for job in jobs:
                    # Fields may come as null in the JSON: .get(key, default) does not cover that
                    title = (job.get("title") or "Título Indisponível").strip()

                    slug = job.get("slug")
                    job_id = job.get("id")
                    if not slug or not job_id:
                        continue
                    link = f"https://{slug}.vagas.solides.com.br/vaga/{job_id}"

                    company = (job.get("companyName") or UNKNOWN_COMPANY).strip()
                    blocked, reason = check(title, company)
                    if blocked:
                        print(f"   {reason}")
                        continue

                    if db.is_known(link):
                        continue

                    created_at = job.get("createdAt", "")
                    if created_at:
                        try:
                            published = datetime.strptime(created_at[:10], "%Y-%m-%d").replace(tzinfo=BRT)
                            date = published.strftime("%d/%m/%Y")
                            if datetime.now(BRT) - published > timedelta(days=max_age_days):
                                print(f"   📅 Vaga antiga ({date}). Pulando.")
                                continue
                        except Exception:
                            date = created_at
                    else:
                        date = "Não informado"

                    city = job.get("city") or {}
                    state = job.get("state") or {}
                    location = f"{city.get('name') or ''} - {state.get('code') or ''}".strip(" -")
                    if not location:
                        location = "Brasil"

                    api_workplace = (job.get("jobType") or "").lower()
                    workplace = api_workplace.capitalize() if api_workplace else "Não informado"

                    send(db, link, title, company, date,
                         build_message(name, title, company, location, workplace, date, link), Source.SOLIDES)

                if page >= total_pages:
                    break

            except Exception as e:
                print(f"   ⚠️  Erro: {e}")
                errors.append(describe_failure(name, e))
                break
