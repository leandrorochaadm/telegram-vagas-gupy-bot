"""Unit tests for the InHire job scan (inhire.py, run through main.py) (tenant removal + Telegram error alert).

Run: python -m unittest discover -s tests -v
"""
import os
import sqlite3
import sys
import unittest
from datetime import datetime, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import inhire  # noqa: E402
import inhire_discovery  # noqa: E402
import main  # noqa: E402
from fake_store import FakeStore  # noqa: E402
from store import Source, StoreError  # noqa: E402

SQLITE_REMOVED = "SQLite was replaced by the PocketBase store: the *StoreTest classes cover this"
NOW = datetime(2026, 9, 29, tzinfo=timezone.utc)


def response(status=200, text="", json_data=None):
    resp = mock.Mock(status_code=status, text=text)
    resp.json.return_value = json_data or {}
    return resp


def jobs_page(*jobs, tenant_name="Acme"):
    return response(json_data={"tenantName": tenant_name, "jobsPage": list(jobs)})


def job(title="Desenvolvedor Flutter Pleno", workplace="remote", job_id="1"):
    return {"status": "published", "displayName": title, "workplaceType": workplace,
            "jobId": job_id, "location": "Brasil"}


@unittest.skip(SQLITE_REMOVED)
class BuscarVagasInhireTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.cursor = self.conn.cursor()
        self.cursor.execute("CREATE TABLE vagas_enviadas (link TEXT PRIMARY KEY, data_publicacao TEXT, titulo TEXT)")
        inhire_discovery.init_tables(self.cursor)
        self.cursor.executemany("INSERT INTO inhire_tenants VALUES (?, '2026-09-29')", [("acme",), ("beta",)])
        patches = [
            # Discovery already covered in test_inhire_discovery: return what is in the db
            mock.patch.object(inhire.inhire_discovery, "discover",
                              side_effect=lambda conn, cursor, **kw: inhire_discovery.load_tenants(cursor)),
            mock.patch.object(main, "enviar_telegram"),
            mock.patch.object(main, "registrar_e_enviar"),
            mock.patch.object(main, "filtros_basicos", return_value=(False, "")),
            mock.patch.object(main.time, "sleep"),
        ]
        self.discover, self.telegram, self.send, _, _ = [p.start() for p in patches]
        main._avisos.clear()
        self.addCleanup(main._avisos.clear)
        for p in patches:
            self.addCleanup(p.stop)

    def tearDown(self):
        self.conn.close()

    def scan(self, *responses):
        with mock.patch.object(main.requests, "get", side_effect=list(responses)):
            main.buscar_vagas_inhire(self.conn, self.cursor)
        main.enviar_avisos(self.conn, self.cursor)

    def test_sends_matching_job_without_alert(self):
        self.scan(jobs_page(job()), jobs_page(job(title="Designer")))
        self.send.assert_called_once()
        self.assertIn("acme.inhire.app/vagas/1/", self.send.call_args.args[2])
        self.telegram.assert_not_called()

    def test_removes_tenant_only_when_inhire_says_it_does_not_exist(self):
        self.scan(response(404, '{"message":"Tenant not found"}'), jobs_page())
        self.assertEqual(inhire_discovery.load_tenants(self.cursor), ["beta"])
        self.telegram.assert_not_called()

    def test_generic_404_keeps_tenants_and_alerts(self):
        self.scan(*[response(404, "Not Found")] * 4)
        self.assertEqual(inhire_discovery.load_tenants(self.cursor), ["acme", "beta"])
        self.telegram.assert_called_once()
        alert = self.telegram.call_args.args[0]
        self.assertIn("2 de 2 empresas não responderam", alert)
        self.assertIn("acme (404)", alert)

    def test_network_error_is_alerted(self):
        self.scan(main.requests.ConnectionError("down"), main.requests.ConnectionError("down"), jobs_page())
        self.assertIn("acme (sem resposta)", self.telegram.call_args.args[0])

    def test_unreadable_answer_is_alerted_as_read_error(self):
        broken = response()
        broken.json.side_effect = ValueError("not json")
        self.scan(broken, jobs_page())
        alert = self.telegram.call_args.args[0]
        self.assertIn("Não foi possível ler as vagas de 1 de 2 empresas", alert)
        self.assertNotIn("não responderam", alert)

    def test_null_fields_skip_only_that_job(self):
        broken = {"status": "published", "displayName": None, "workplaceType": None, "jobId": "9"}
        self.scan(jobs_page(broken, job()), jobs_page())
        self.send.assert_called_once()
        self.telegram.assert_not_called()

    def test_term_must_be_a_whole_word(self):
        with mock.patch.object(main, "FILTROS_INHIRE",
                               [{"nome": "GO · REMOTO", "termo": "go"}]):
            self.scan(jobs_page(job(title="Analista Google")), jobs_page(job(title="Dev Go Pleno")))
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[3], "Dev Go Pleno")

    def test_only_remote_jobs_are_sent(self):
        self.scan(jobs_page(job(workplace="On-site", job_id="1"), job(workplace="Hybrid", job_id="2"),
                            job(workplace="Remote", job_id="3")),
                  jobs_page())
        self.send.assert_called_once()
        self.assertIn("/vagas/3/", self.send.call_args.args[2])

    def test_many_missing_tenants_are_kept_and_alerted(self):
        not_found = response(404, '{"message":"Tenant not found"}')
        with mock.patch.object(main, "MAX_REMOCOES_INHIRE", 1):
            self.scan(not_found, not_found)
        self.assertEqual(inhire_discovery.load_tenants(self.cursor), ["acme", "beta"])
        alert = self.telegram.call_args.args[0]
        self.assertIn("2 de 2 empresas não existem", alert)
        self.assertIn("nenhuma foi apagada", alert)

    def test_missing_tenants_up_to_the_limit_are_removed(self):
        not_found = response(404, '{"message":"Tenant not found"}')
        with mock.patch.object(main, "MAX_REMOCOES_INHIRE", 2):
            self.scan(not_found, not_found)
        self.assertEqual(inhire_discovery.load_tenants(self.cursor), [])
        self.telegram.assert_not_called()

    def test_alert_lists_at_most_the_limit(self):
        with mock.patch.object(main, "LIMITE_ITENS_NO_AVISO", 1):
            self.scan(*[response(500)] * 4)
        alert = self.telegram.call_args.args[0]
        self.assertIn("acme (500) e mais 1", alert)
        self.assertNotIn("beta", alert)

    def test_discovery_errors_are_alerted_in_one_message(self):
        def discover(conn, cursor, **kw):
            kw["errors"].append('O Yahoo não respondeu à busca "<q>".')
            return ["acme"]
        self.discover.side_effect = discover
        self.scan(response(500), response(500))
        self.telegram.assert_called_once()
        alert = self.telegram.call_args.args[0]
        self.assertIn("&lt;q&gt;", alert)  # escaped for Telegram's HTML mode
        self.assertIn("1 de 1 empresas não responderam", alert)

    def test_retries_once_before_counting_a_failure(self):
        self.scan(response(400), jobs_page(job()), main.requests.Timeout("slow"), jobs_page())
        self.send.assert_called_once()
        self.telegram.assert_not_called()

    def test_tenant_not_found_is_not_retried(self):
        with mock.patch.object(main.requests, "get",
                               side_effect=[response(404, '{"message":"Tenant not found"}'), jobs_page()]) as get:
            main.buscar_vagas_inhire(self.conn, self.cursor)
        self.assertEqual(get.call_count, 2)

    def test_unexpected_error_is_alerted_and_does_not_raise(self):
        self.discover.side_effect = sqlite3.OperationalError("database is locked")
        main.buscar_vagas_inhire(self.conn, self.cursor)
        main.enviar_avisos(self.conn, self.cursor)
        self.assertIn("database is locked", self.telegram.call_args.args[0])


class BackendAcrossRunsTest(unittest.TestCase):
    """A back-end job found in one run is kept for the analysis once and skipped in the next runs."""

    def setUp(self):
        self.db = FakeStore()
        self.db.add_inhire_tenants(["acme"], NOW)
        patches = [
            mock.patch.object(inhire.inhire_discovery, "discover",
                              side_effect=lambda db, **kw: db.inhire_tenants()),
            mock.patch.object(main, "enviar_telegram", return_value=True),
            mock.patch.object(main.time, "sleep"),
        ]
        _, self.telegram, _ = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        for state in (main._enviados_sessao, main._falhas_envio, main._avisos):
            state.clear()
            self.addCleanup(state.clear)

    def scan(self):
        page = jobs_page(job(title="Desenvolvedor Back-end Pleno", job_id="7"))
        with mock.patch.object(main.requests, "get", return_value=page), \
             mock.patch.object(main, "registrar_e_enviar", wraps=main.registrar_e_enviar) as send:
            main.buscar_vagas_inhire(self.db)
        return send

    def test_backend_job_is_kept_once_and_skipped_next_run(self):
        first = self.scan()
        self.assertEqual(first.call_count, 1)
        self.assertEqual(len(self.db.analysis_only), 1)
        link = next(iter(self.db.analysis_only))
        self.assertIn(link, self.db.descriptions)
        second = self.scan()
        second.assert_not_called()
        self.assertEqual(len(self.db.descriptions), 1)
        self.telegram.assert_not_called()
        self.assertEqual(main._avisos, [])


class UtcServerClock(datetime):
    """02:00 UTC on 21/10, still 23:00 of 20/10 in Brasília. A naive now() is the UTC server's clock."""

    @classmethod
    def now(cls, tz=None):
        instant = datetime(2026, 10, 21, 2, tzinfo=timezone.utc)
        return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)


class BuscarVagasInhireStoreTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeStore()
        self.db.add_inhire_tenants(["acme", "beta"], NOW)
        patches = [
            # Discovery already covered in test_inhire_discovery: return what is in the db
            mock.patch.object(inhire.inhire_discovery, "discover",
                              side_effect=lambda db, **kw: db.inhire_tenants()),
            mock.patch.object(main, "enviar_telegram"),
            mock.patch.object(main, "registrar_e_enviar"),
            mock.patch.object(main, "filtros_basicos", return_value=(False, "")),
            mock.patch.object(main.time, "sleep"),
        ]
        self.discover, self.telegram, self.send, _, _ = [p.start() for p in patches]
        main._avisos.clear()
        self.addCleanup(main._avisos.clear)
        for p in patches:
            self.addCleanup(p.stop)

    def scan(self, *responses):
        with mock.patch.object(main.requests, "get", side_effect=list(responses)):
            main.buscar_vagas_inhire(self.db)
        main.enviar_avisos(self.db)

    def test_sends_matching_job_without_alert(self):
        self.scan(jobs_page(job()), jobs_page(job(title="Designer")))
        self.send.assert_called_once()
        self.assertIn("acme.inhire.app/vagas/1/", self.send.call_args.args[1])
        self.telegram.assert_not_called()

    def test_message_date_is_the_brasilia_day(self):
        with mock.patch.object(inhire, "datetime", UtcServerClock):
            self.scan(jobs_page(job()), jobs_page(job(title="Designer")))
        date, message = self.send.call_args.args[4:6]
        self.assertEqual(date, "20/10/2026")
        self.assertIn("20/10/2026", message)
        self.assertNotIn("21/10/2026", message)

    def test_removes_tenant_only_when_inhire_says_it_does_not_exist(self):
        self.scan(response(404, '{"message":"Tenant not found"}'), jobs_page())
        self.assertEqual(self.db.inhire_tenants(), ["beta"])
        self.telegram.assert_not_called()

    def test_generic_404_keeps_tenants_and_alerts(self):
        self.scan(*[response(404, "Not Found")] * 4)
        self.assertEqual(self.db.inhire_tenants(), ["acme", "beta"])
        self.telegram.assert_called_once()
        alert = self.telegram.call_args.args[0]
        self.assertIn("2 de 2 empresas não responderam", alert)
        self.assertIn("acme (404)", alert)

    def test_network_error_is_alerted(self):
        self.scan(main.requests.ConnectionError("down"), main.requests.ConnectionError("down"), jobs_page())
        self.assertIn("acme (sem resposta)", self.telegram.call_args.args[0])

    def test_unreadable_answer_is_alerted_as_read_error(self):
        broken = response()
        broken.json.side_effect = ValueError("not json")
        self.scan(broken, jobs_page())
        alert = self.telegram.call_args.args[0]
        self.assertIn("Não foi possível ler as vagas de 1 de 2 empresas", alert)
        self.assertNotIn("não responderam", alert)

    def test_null_fields_skip_only_that_job(self):
        broken = {"status": "published", "displayName": None, "workplaceType": None, "jobId": "9"}
        self.scan(jobs_page(broken, job()), jobs_page())
        self.send.assert_called_once()
        self.telegram.assert_not_called()

    def test_term_must_be_a_whole_word(self):
        with mock.patch.object(main, "FILTROS_INHIRE",
                               [{"nome": "GO · REMOTO", "termo": "go"}]):
            self.scan(jobs_page(job(title="Analista Google")), jobs_page(job(title="Dev Go Pleno")))
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[2], "Dev Go Pleno")

    def test_only_remote_jobs_are_sent(self):
        self.scan(jobs_page(job(workplace="On-site", job_id="1"), job(workplace="Hybrid", job_id="2"),
                            job(workplace="Remote", job_id="3")),
                  jobs_page())
        self.send.assert_called_once()
        self.assertIn("/vagas/3/", self.send.call_args.args[1])

    def test_backend_filter_takes_every_spelling_and_leaves_mobile_out(self):
        titles = ["Dev Backend", "Dev Back-end", "Dev Back End", "Dev Back_end", "Dev Back\u2011end",
                  "Back-end Kotlin", "Dev Java"]
        jobs = [job(title=title, job_id=str(n)) for n, title in enumerate(titles)]
        with mock.patch.object(main, "FILTROS_INHIRE",
                               [{"nome": "BACKEND · REMOTO", "grupo": inhire.job_track.Track.BACKEND}]):
            self.scan(jobs_page(*jobs), jobs_page())
        self.assertEqual([c.args[2] for c in self.send.call_args_list], titles[:5])

    def test_many_missing_tenants_are_kept_and_alerted(self):
        not_found = response(404, '{"message":"Tenant not found"}')
        with mock.patch.object(main, "MAX_REMOCOES_INHIRE", 1):
            self.scan(not_found, not_found)
        self.assertEqual(self.db.inhire_tenants(), ["acme", "beta"])
        alert = self.telegram.call_args.args[0]
        self.assertIn("2 de 2 empresas não existem", alert)
        self.assertIn("nenhuma foi apagada", alert)

    def test_missing_tenants_up_to_the_limit_are_removed(self):
        not_found = response(404, '{"message":"Tenant not found"}')
        with mock.patch.object(main, "MAX_REMOCOES_INHIRE", 2):
            self.scan(not_found, not_found)
        self.assertEqual(self.db.inhire_tenants(), [])
        self.telegram.assert_not_called()

    def test_alert_lists_at_most_the_limit(self):
        with mock.patch.object(main, "LIMITE_ITENS_NO_AVISO", 1):
            self.scan(*[response(500)] * 4)
        alert = self.telegram.call_args.args[0]
        self.assertIn("acme (500) e mais 1", alert)
        self.assertNotIn("beta", alert)

    def test_discovery_errors_are_alerted_in_one_message(self):
        def discover(db, **kw):
            kw["errors"].append('O Yahoo não respondeu à busca "<q>".')
            return ["acme"]
        self.discover.side_effect = discover
        self.scan(response(500), response(500))
        self.telegram.assert_called_once()
        alert = self.telegram.call_args.args[0]
        self.assertIn("&lt;q&gt;", alert)  # escaped for Telegram's HTML mode
        self.assertIn("1 de 1 empresas não responderam", alert)

    def test_retries_once_before_counting_a_failure(self):
        self.scan(response(400), jobs_page(job()), main.requests.Timeout("slow"), jobs_page())
        self.send.assert_called_once()
        self.telegram.assert_not_called()

    def test_tenant_not_found_is_not_retried(self):
        with mock.patch.object(main.requests, "get",
                               side_effect=[response(404, '{"message":"Tenant not found"}'), jobs_page()]) as get:
            main.buscar_vagas_inhire(self.db)
        self.assertEqual(get.call_count, 2)

    def test_unexpected_error_is_alerted_and_does_not_raise(self):
        self.discover.side_effect = StoreError("o banco de vagas não respondeu")
        main.buscar_vagas_inhire(self.db)
        main.enviar_avisos(self.db)
        self.assertIn("o banco de vagas não respondeu", self.telegram.call_args.args[0])

    def test_sends_with_the_inhire_source(self):
        self.scan(jobs_page(job()), jobs_page())
        self.assertIs(self.send.call_args.args[0], self.db)
        self.assertIs(self.send.call_args.args[-1], Source.INHIRE)

    def test_already_sent_link_is_skipped(self):
        self.db.mark_sent("https://acme.inhire.app/vagas/1/desenvolvedor-flutter-pleno", "", "")
        self.scan(jobs_page(job()), jobs_page())
        self.send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
