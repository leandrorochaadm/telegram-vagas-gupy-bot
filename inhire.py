"""InHire job search (public JSON API, one request per company).

The list of companies comes from inhire_discovery.py. Only remote jobs are sent.
"""
import html
import re
import time
import unicodedata
from collections.abc import Callable
from datetime import datetime, timedelta

import requests

import inhire_discovery
import job_track
from brt import BRT
from http_proxy import scraper_proxies
from store import Source, Store

API_URL = "https://api.inhire.app/job-posts/public/pages"


def title_matcher(job_filter: dict) -> Callable[[str], bool]:
    """Title test of a filter: the track's rule ("grupo") or one whole-word term ("termo")."""
    track = job_filter.get("grupo")
    if track is not None:
        return lambda title: job_track.track_of(title) is track
    pattern = job_track.whole_words([job_filter["termo"]])
    return lambda title: pattern.search(title.lower()) is not None


def get_with_retry(url: str, headers: dict, *, retry_pause: int, proxy: str | None = None) -> requests.Response:
    """GET on the InHire API with one retry: it sometimes fails and comes back right after."""
    for attempt in range(2):
        try:
            resp = requests.get(url, headers=headers, timeout=15, proxies=scraper_proxies(proxy))
        except requests.RequestException:
            if attempt == 1:
                raise
        else:
            if resp.status_code == 200 or "Tenant not found" in resp.text or attempt == 1:
                return resp
        time.sleep(retry_pause)


def job_link(tenant: str, job_id: str, title: str) -> str:
    slug = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("utf-8")
    slug = re.sub(r"[^\w\s-]", "", slug).strip().lower()
    slug = re.sub(r"[-\s]+", "-", slug)
    return f"https://{tenant}.inhire.app/vagas/{job_id}/{slug}"


def build_message(filter_name: str, title: str, company: str, location: str, date: str, link: str) -> str:
    esc = lambda v: html.escape(str(v))  # noqa: E731
    return (
        f"🟣 <b>INHIRE — {filter_name}</b>\n\n"
        f"💼 <b>Vaga:</b> {esc(title)}\n"
        f"🏢 <b>Empresa:</b> {esc(company)}\n"
        f"📍 <b>Local:</b> {esc(location)}\n"
        f"💻 <b>Modelo:</b> Remoto\n"
        f"📅 <b>Data (Descoberta):</b> {date}\n\n"
        f"🔗 <a href='{esc(link)}'>Aplicar na Inhire</a>"
    )


def search_jobs(db: Store, *, filters: list[dict], discovery_queries: list[str], brave_api_key: str | None,
                discovery_every: timedelta, retry_pause: int, max_removals: int, user_agent: str,
                send: Callable, check: Callable[[str, str], tuple[bool, str]],
                summarize: Callable[[list[str]], str], errors: list[str] | None = None,
                proxy: str | None = None) -> None:
    """Discover companies, read the jobs of each one and send the unseen remote jobs that match a filter.

    filters: {"nome", "termo"} or {"nome", "grupo": job_track.Track}.
    discovery_queries, brave_api_key, discovery_every: passed to inhire_discovery.discover.
    retry_pause: seconds before repeating a failed request.
    max_removals: most companies removed in one run; above it, none is removed and an alert is added.
    check: main.filtros_basicos(title, company) -> (blocked, reason).
    send: (db, link, title, company, date, message, source: Source) -> None; registers the job.
    summarize: main.resumir_lista(items) -> the items in one line, cut at the alert's limit.
    errors: failed searches are appended here, as sentences ready for the Telegram alert.
    proxy: SOCKS/HTTP proxy URL for the requests (WARP on the VPS).
    """
    errors = [] if errors is None else errors
    headers = {"User-Agent": user_agent}

    tenants = inhire_discovery.discover(
        db,
        queries=discovery_queries,
        brave_api_key=brave_api_key,
        every=discovery_every,
        errors=errors,
        proxy=proxy,
    )
    print(f"   📋 {len(tenants)} empresas para verificar")
    matchers = [(job_filter, title_matcher(job_filter)) for job_filter in filters]
    unanswered = []
    unreadable = []
    missing = []

    for tenant in tenants:
        print(f"\n   🏢 {tenant.upper()}...")
        headers["X-Tenant"] = tenant

        try:
            resp = get_with_retry(API_URL, headers, retry_pause=retry_pause, proxy=proxy)
            # Only InHire's exact answer counts: a generic 404 (API down or address
            # changed) does not mean the company left
            if resp.status_code == 404 and "Tenant not found" in resp.text:
                print("   🗑️  Empresa não existe na Inhire")
                missing.append(tenant)
                continue
            if resp.status_code != 200:
                print(f"   🛑 HTTP {resp.status_code}")
                unanswered.append(f"{tenant} ({resp.status_code})")
                continue

            data = resp.json()
            jobs = data.get("jobsPage", [])
            company = data.get("tenantName", tenant.capitalize())

            if not jobs:
                print("   🔚 Nenhuma vaga encontrada.")
                continue

            for job_filter, matches_title in matchers:
                for job in jobs:
                    if job.get("status") != "published":
                        continue

                    # Fields may come as null: .get(key, default) does not cover that
                    title = job.get("displayName") or "Título Indisponível"
                    if not matches_title(title):
                        continue

                    if (job.get("workplaceType") or "").lower() != "remote":
                        continue

                    link = job_link(tenant, job.get("jobId"), title)

                    blocked, reason = check(title, company)
                    if blocked:
                        print(f"   {reason}")
                        continue

                    if db.is_known(link):
                        continue

                    location = job.get("location") or "Não informado"
                    date = datetime.now(BRT).strftime("%d/%m/%Y")
                    send(db, link, title, company, date,
                         build_message(job_filter["nome"], title, company, location, date, link), Source.INHIRE)

        except requests.RequestException as e:
            print(f"   ⚠️  Inhire não respondeu para {tenant}: {e}")
            unanswered.append(f"{tenant} (sem resposta)")
        except Exception as e:
            print(f"   ⚠️  Erro ao ler vagas de {tenant}: {e}")
            unreadable.append(tenant)

    # Removed at the end, and only when few: many at once points to a change in
    # InHire, and removing them would empty the database
    if len(missing) > max_removals:
        errors.append(f"A Inhire disse que {len(missing)} de {len(tenants)} empresas não existem. "
                      "Parece uma mudança na Inhire, então nenhuma foi apagada.")
    else:
        for tenant in missing:
            db.remove_inhire_tenant(tenant)
        if missing:
            print(f"   🗑️  {len(missing)} empresas removidas da lista: {', '.join(missing)}")

    if unanswered:
        errors.append(f"{len(unanswered)} de {len(tenants)} empresas não responderam: {summarize(unanswered)}.")
    if unreadable:
        errors.append(f"Não foi possível ler as vagas de {len(unreadable)} de {len(tenants)} empresas "
                      f"(a resposta veio num formato inesperado): {summarize(unreadable)}.")
