"""Unit tests for the Telegram delivery and the single error alert in main.py.

Run: python -m unittest discover -s tests -v
"""
import os
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import main  # noqa: E402
from fake_store import FakeStore  # noqa: E402
from store import UNKNOWN_COMPANY, Collection, Source, StoreError, StoreFailure  # noqa: E402

SQLITE_REMOVED = "SQLite was replaced by the PocketBase store: the *StoreTest classes cover this"

NOW = datetime(2026, 9, 29, 12, 0, tzinfo=timezone.utc)


def response(status=200, json_data=None):
    resp = mock.Mock(status_code=status, text="")
    resp.json.return_value = json_data or {}
    return resp


class AlertTestCase(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.cursor = self.conn.cursor()
        self.cursor.execute("CREATE TABLE vagas_enviadas (link TEXT PRIMARY KEY, data_publicacao TEXT, titulo TEXT)")
        for state in (main._enviados_sessao, main._falhas_envio, main._avisos):
            state.clear()
            self.addCleanup(state.clear)
        patches = [
            mock.patch.object(main, "enviar_telegram", return_value=True),
            mock.patch.object(main.time, "sleep"),
        ]
        self.telegram, self.sleep = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)

    def tearDown(self):
        self.conn.close()

    def flush(self, now=None):
        self.telegram.reset_mock()
        main.enviar_avisos(self.conn, self.cursor, agora=now)

    def pending(self):
        return self.cursor.execute("SELECT fonte, texto FROM avisos_pendentes").fetchall()


class EnviarTelegramTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(main.time, "sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, *responses):
        with mock.patch.object(main.requests, "post", side_effect=list(responses)) as post:
            result = main.enviar_telegram("msg")
        return result, post

    def test_waits_what_telegram_asks_and_retries_once(self):
        limited = response(429, {"parameters": {"retry_after": 7}})
        result, post = self.post(limited, response(200))
        self.assertTrue(result)
        self.assertEqual(post.call_count, 2)
        self.sleep.assert_called_once_with(7)

    def test_gives_up_when_the_wait_is_too_long(self):
        result, post = self.post(response(429, {"parameters": {"retry_after": main.MAX_ESPERA_TELEGRAM + 1}}))
        self.assertFalse(result)
        self.assertEqual(post.call_count, 1)

    def test_other_refusals_are_not_retried(self):
        result, post = self.post(response(400))
        self.assertFalse(result)
        self.assertEqual(post.call_count, 1)

    def test_network_error_returns_false(self):
        result, _ = self.post(main.requests.ConnectionError("down"))
        self.assertFalse(result)

    def test_network_error_log_does_not_show_the_token(self):
        error = main.requests.ConnectionError("Max retries exceeded with url: /botSECRET-TOKEN/sendMessage")
        with mock.patch("builtins.print") as printed:
            self.post(error)
        log = " ".join(str(arg) for call in printed.call_args_list for arg in call.args)
        self.assertNotIn("SECRET-TOKEN", log)
        self.assertIn("ConnectionError", log)


@unittest.skip(SQLITE_REMOVED)
class RegistrarEEnviarTest(AlertTestCase):
    def send(self, link="https://x/1", title="Dev Flutter"):
        main.registrar_e_enviar(self.conn, self.cursor, link, title, "Acme", "29/09/2026", "msg", "GUPY")

    def saved_links(self):
        return [row[0] for row in self.cursor.execute("SELECT link FROM vagas_enviadas")]

    def test_delivered_job_is_saved(self):
        self.send()
        self.assertEqual(self.saved_links(), ["https://x/1"])
        self.sleep.assert_called_once_with(main.PAUSA_ENTRE_VAGAS)

    def test_same_job_from_another_source_is_not_sent_on_the_next_run(self):
        self.send("https://gupy/1")
        self.send("https://linkedin/1")  # same title and company, other source
        self.assertEqual(self.telegram.call_count, 1)
        self.assertCountEqual(self.saved_links(), ["https://gupy/1", "https://linkedin/1"])

        main._enviados_sessao.clear()  # next run
        for link in ("https://gupy/1", "https://linkedin/1"):
            if not main.ja_enviada(self.cursor, link):
                self.send(link)
        self.assertEqual(self.telegram.call_count, 1)

    def test_refused_job_is_not_saved_so_next_run_retries(self):
        self.telegram.return_value = False
        self.send()
        self.assertEqual(self.saved_links(), [])
        self.assertEqual(main._falhas_envio, ["Dev Flutter (GUPY)"])

    def test_refused_jobs_go_into_the_alert(self):
        self.telegram.return_value = False
        self.send("https://x/1", "Dev Flutter <Pleno>")
        self.send("https://x/2", "Dev Flutter Sênior")
        main.anotar_falhas_envio()
        self.telegram.return_value = True
        self.flush()
        alert = self.telegram.call_args.args[0]
        self.assertIn("2 vagas não chegaram ao grupo", alert)
        self.assertIn("Dev Flutter &lt;Pleno&gt; (GUPY)", alert)


@unittest.skip(SQLITE_REMOVED)
class EnviarAvisosTest(AlertTestCase):
    def test_every_source_goes_in_one_message(self):
        main.anotar_avisos("GUPY", ["FLUTTER: a Gupy recusou a busca (403)."])
        main.anotar_avisos("WEB", ["FLUTTER: a Brave não respondeu."])
        self.flush()
        self.telegram.assert_called_once()
        alert = self.telegram.call_args.args[0]
        self.assertIn("<b>GUPY</b>\n• FLUTTER: a Gupy recusou a busca (403).", alert)
        self.assertIn("<b>WEB</b>\n• FLUTTER: a Brave não respondeu.", alert)
        self.assertEqual(self.pending(), [])

    def test_nothing_is_sent_without_problems(self):
        self.flush()
        self.telegram.assert_not_called()

    def test_waits_the_interval_and_sends_everything_together(self):
        main.anotar_avisos("GUPY", ["erro 1"])
        self.flush(NOW)
        main.anotar_avisos("LINKEDIN", ["erro 2"])
        self.flush(NOW + timedelta(minutes=main.INTERVALO_AVISOS_MIN - 1))
        self.telegram.assert_not_called()
        self.assertEqual(self.pending(), [("LINKEDIN", "erro 2")])

        main.anotar_avisos("WEB", ["erro 3"])
        self.flush(NOW + timedelta(minutes=main.INTERVALO_AVISOS_MIN))
        alert = self.telegram.call_args.args[0]
        self.assertIn("erro 2", alert)
        self.assertIn("erro 3", alert)
        self.assertEqual(self.pending(), [])

    def test_failed_alert_is_kept_for_the_next_one(self):
        self.telegram.return_value = False
        main.anotar_avisos("GUPY", ["erro 1"])
        self.flush(NOW)
        self.assertEqual(self.pending(), [("GUPY", "erro 1")])
        self.telegram.return_value = True
        self.flush(NOW + timedelta(minutes=1))  # nothing was sent, so no interval to wait
        self.assertIn("erro 1", self.telegram.call_args.args[0])

    def test_interval_is_measured_in_utc(self):
        main.anotar_avisos("GUPY", ["erro 1"])
        self.flush()  # real clock, as in a run
        sent_at = self.cursor.execute("SELECT enviado_em FROM avisos_enviados").fetchone()[0]
        self.assertEqual(datetime.fromisoformat(sent_at).utcoffset(), timedelta(0))

    def test_problems_stay_in_memory_when_the_database_fails(self):
        main.anotar_avisos("GUPY", ["erro 1"])
        conn = mock.Mock(commit=mock.Mock(side_effect=sqlite3.OperationalError("database is locked")))
        with self.assertRaises(sqlite3.OperationalError):
            main.enviar_avisos(conn, self.cursor, agora=NOW)
        self.assertEqual(main._avisos, [("GUPY", "erro 1")])

    def test_repeated_problem_is_counted_not_repeated(self):
        main.anotar_avisos("LINKEDIN", ["recusou (429)."] * 3)
        self.flush()
        alert = self.telegram.call_args.args[0]
        self.assertEqual(alert.count("recusou (429)."), 1)
        self.assertIn("recusou (429). (3x)", alert)

    def test_long_alert_is_cut_before_telegram_limit(self):
        main.anotar_avisos("INHIRE", [f"empresa {i} " + "x" * 100 for i in range(100)])
        self.flush()
        alert = self.telegram.call_args.args[0]
        self.assertLessEqual(len(alert), main.TAMANHO_MAX_AVISO + 50)
        self.assertRegex(alert, r"… e mais \d+ problemas\.$")


@unittest.skip(SQLITE_REMOVED)
class SourceErrorsTest(AlertTestCase):
    def test_gupy_http_error_is_noted(self):
        with mock.patch.object(main, "FILTROS_GUPY", [{"nome": "FLUTTER", "params": {}}]), \
             mock.patch.object(main.requests, "get", return_value=response(403)):
            main.buscar_vagas_gupy(self.conn, self.cursor)
        self.assertEqual(main._avisos, [("GUPY", "FLUTTER: a Gupy recusou a busca (403).")])

    def test_network_error_is_noted_as_no_answer(self):
        with mock.patch.object(main, "FILTROS_GUPY", [{"nome": "FLUTTER", "params": {}}]), \
             mock.patch.object(main.requests, "get", side_effect=main.requests.Timeout("slow")):
            main.buscar_vagas_gupy(self.conn, self.cursor)
        self.assertEqual(main._avisos, [("GUPY", "FLUTTER: o site não respondeu.")])

    def test_gupy_title_is_escaped(self):
        vaga = {"jobUrl": "https://acme.gupy.io/jobs/1?a=1&b=2", "name": "Dev Flutter <Pleno> & Mobile",
                "careerPageName": "Acme", "publishedDate": datetime.now().strftime("%Y-%m-%dT%H:%M:%S")}
        with mock.patch.object(main, "FILTROS_GUPY", [{"nome": "FLUTTER", "params": {}}]), \
             mock.patch.object(main.requests, "get",
                               side_effect=[response(json_data={"data": [vaga]}), response(json_data={"data": []})]):
            main.buscar_vagas_gupy(self.conn, self.cursor)
        message = self.telegram.call_args.args[0]
        self.assertIn("Dev Flutter &lt;Pleno&gt; &amp; Mobile", message)
        self.assertIn("href='https://acme.gupy.io/jobs/1?a=1&amp;b=2'", message)

    def test_gupy_pages_advance_by_the_configured_limit(self):
        now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        page = lambda n: response(json_data={"data": [
            {"jobUrl": f"https://acme.gupy.io/jobs/{n}", "name": f"Dev Flutter {n}", "careerPageName": "Acme",
             "publishedDate": now}]})
        with mock.patch.object(main, "FILTROS_GUPY", [{"nome": "FLUTTER", "params": {"limit": 15}}]), \
             mock.patch.object(main.requests, "get",
                               side_effect=[page(1), page(2), response(json_data={"data": []})]) as get:
            main.buscar_vagas_gupy(self.conn, self.cursor)
        offsets = [call.kwargs["params"]["offset"] for call in get.call_args_list]
        self.assertEqual(offsets, [0, 15, 30])

    def test_linkedin_retries_with_growing_pauses_until_allowed(self):
        with mock.patch.object(main, "FILTROS_LINKEDIN", [{"nome": "FLUTTER", "params": {}}]), \
             mock.patch.object(main, "PAGINAS_LINKEDIN", 1), \
             mock.patch.object(main.requests, "get", side_effect=[response(429), response(200)]) as get:
            main.buscar_vagas_linkedin(self.conn, self.cursor)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(self.sleep.call_args_list, [mock.call(main.PAUSAS_NOVA_TENTATIVA_LINKEDIN[0])])
        self.assertEqual(main._avisos, [])

    def test_linkedin_still_limited_after_retry_is_noted(self):
        with mock.patch.object(main, "FILTROS_LINKEDIN", [{"nome": "FLUTTER", "params": {}}]), \
             mock.patch.object(main.requests, "get", return_value=response(429)) as get:
            main.buscar_vagas_linkedin(self.conn, self.cursor)
        self.assertEqual(get.call_count, 1 + len(main.PAUSAS_NOVA_TENTATIVA_LINKEDIN))
        self.assertEqual(self.sleep.call_args_list, [mock.call(p) for p in main.PAUSAS_NOVA_TENTATIVA_LINKEDIN])
        self.assertEqual(main._avisos, [("LINKEDIN", "FLUTTER: o LinkedIn recusou a busca (429).")])

    def test_linkedin_posts_brave_refusal_is_noted(self):
        def refuse(api_key, query, pages, errors, excluded_terms):
            errors.append("código 429")
            return []
        with mock.patch.object(main, "BRAVE_API_KEY", "key"), \
             mock.patch.object(main, "LINKEDIN_LI_AT", None), \
             mock.patch.object(main, "FILTROS_POSTS_LINKEDIN", [{"nome": "POSTS", "termo": "flutter"}]), \
             mock.patch.object(main.linkedin_posts, "search_posts", side_effect=refuse):
            main.buscar_posts_linkedin(self.conn, self.cursor)
        self.assertEqual(main._avisos, [("LINKEDIN PUBLICAÇÕES", "POSTS: a Brave recusou a busca (código 429).")])

    def test_web_errors_are_noted(self):
        def fail(conn, cursor, **kw):
            kw["errors"].append("FLUTTER: a Brave não respondeu.")
        with mock.patch.object(main.web_search, "search_jobs", side_effect=fail):
            main.buscar_vagas_web(self.conn, self.cursor)
        self.assertEqual(main._avisos, [("WEB", "FLUTTER: a Brave não respondeu.")])

    def test_unexpected_error_is_noted_and_does_not_raise(self):
        with mock.patch.object(main, "FILTROS_GUPY", None):
            main.buscar_vagas_gupy(self.conn, self.cursor)
        self.assertIn("A varredura parou no meio por um erro inesperado", main._avisos[0][1])


@unittest.skip(SQLITE_REMOVED)
class MainTest(AlertTestCase):
    def run_main(self, **patches):
        sources = ["buscar_vagas_gupy", "buscar_vagas_programathor", "buscar_vagas_linkedin",
                   "buscar_posts_linkedin", "buscar_vagas_inhire", "buscar_vagas_solides", "buscar_vagas_web"]
        with mock.patch.multiple(main, TOKEN="t", CHAT_ID="c", **{name: mock.DEFAULT for name in sources}), \
             mock.patch.multiple(main, **patches):
            main.main()

    def test_database_error_is_alerted_directly_and_stops_the_run(self):
        with mock.patch.object(main, "buscar_vagas_gupy") as gupy:
            self.run_main(iniciar_banco=mock.Mock(side_effect=sqlite3.OperationalError("disk I/O error")))
        gupy.assert_not_called()
        self.assertIn("disk I/O error", self.telegram.call_args.args[0])

    def test_alert_storage_error_sends_this_run_problems_directly(self):
        main.anotar_avisos("GUPY", ["erro 1"])
        self.run_main(iniciar_banco=mock.Mock(return_value=(self.conn, self.cursor)),
                      enviar_avisos=mock.Mock(side_effect=sqlite3.OperationalError("database is locked")))
        alert = self.telegram.call_args.args[0]
        self.assertIn("erro 1", alert)
        self.assertIn("database is locked", alert)

    def test_missing_beautifulsoup_is_alerted_once(self):
        self.run_main(BS4_DISPONIVEL=False, iniciar_banco=mock.Mock(return_value=(self.conn, self.cursor)),
                      enviar_avisos=mock.DEFAULT)
        self.assertEqual(main._avisos, [("BOT", main.AVISO_SEM_BS4)])


class StoreAlertTestCase(unittest.TestCase):
    def setUp(self):
        self.db = FakeStore()
        for state in (main._enviados_sessao, main._falhas_envio, main._avisos):
            state.clear()
            self.addCleanup(state.clear)
        patches = [
            mock.patch.object(main, "enviar_telegram", return_value=True),
            mock.patch.object(main.time, "sleep"),
        ]
        self.telegram, self.sleep = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)

    def flush(self, now=None):
        self.telegram.reset_mock()
        main.enviar_avisos(self.db, agora=now)

    def pending(self):
        return [(a.label, a.text) for a in self.db.pending_alerts()]


class RegistrarEEnviarStoreTest(StoreAlertTestCase):
    def send(self, link="https://x/1", title="Dev Flutter"):
        main.registrar_e_enviar(self.db, link, title, "Acme", "29/09/2026", "msg", Source.GUPY)

    def test_delivered_job_is_saved(self):
        self.send()
        self.assertEqual(list(self.db.sent), ["https://x/1"])
        self.sleep.assert_called_once_with(main.PAUSA_ENTRE_VAGAS)

    def test_same_job_from_another_source_is_not_sent_on_the_next_run(self):
        self.send("https://gupy/1")
        self.send("https://linkedin/1")  # same title and company, other source
        self.assertEqual(self.telegram.call_count, 1)
        self.assertCountEqual(self.db.sent, ["https://gupy/1", "https://linkedin/1"])

        main._enviados_sessao.clear()  # next run
        for link in ("https://gupy/1", "https://linkedin/1"):
            if not self.db.is_sent(link):
                self.send(link)
        self.assertEqual(self.telegram.call_count, 1)

    def test_refused_job_is_not_saved_so_next_run_retries(self):
        self.telegram.return_value = False
        self.send()
        self.assertEqual(list(self.db.sent), [])
        self.assertEqual(main._falhas_envio, ["Dev Flutter (GUPY)"])

    def test_refused_jobs_go_into_the_alert(self):
        self.telegram.return_value = False
        self.send("https://x/1", "Dev Flutter <Pleno>")
        self.send("https://x/2", "Dev Flutter Sênior")
        main.anotar_falhas_envio()
        self.telegram.return_value = True
        self.flush()
        alert = self.telegram.call_args.args[0]
        self.assertIn("2 vagas não chegaram ao grupo", alert)
        self.assertIn("Dev Flutter &lt;Pleno&gt; (GUPY)", alert)

    def test_delivered_job_survives_a_store_failure_on_save(self):
        self.db.fail_with = StoreError("down")
        self.send()
        self.assertEqual(self.telegram.call_count, 1)
        self.assertEqual([source for source, _ in main._avisos], [Source.BOT])

    def test_duplicate_not_saved_is_noted(self):
        self.send("https://gupy/1")
        self.db.fail_with = StoreError("down")
        self.send("https://linkedin/1")
        self.assertEqual(self.telegram.call_count, 1)
        self.assertEqual([source for source, _ in main._avisos], [Source.BOT])

    def test_queued_run_stores_the_job_instead_of_sending(self):
        with mock.patch.object(main, "_queue_jobs", True):
            self.send()
        self.telegram.assert_not_called()
        self.assertEqual(self.db.count(Collection.QUEUED_JOBS), 1)
        self.assertEqual(self.db.queued_jobs()[0].source, Source.GUPY)

    def test_send_queued_jobs_sends_and_clears_the_queue(self):
        with mock.patch.object(main, "_queue_jobs", True):
            self.send("https://x/1", "Dev Flutter")
        main.send_queued_jobs(self.db)
        self.assertEqual(self.telegram.call_count, 1)
        self.assertEqual(self.db.count(Collection.QUEUED_JOBS), 0)
        self.assertEqual(list(self.db.sent), ["https://x/1"])

    def queue_copies(self, company="Acme"):
        for link, source in (("https://a/1", Source.GUPY), ("https://b/1", Source.LINKEDIN)):
            self.db.queue_job(link, "Dev Flutter", company, "01/10", "msg " + link, source)

    def test_refused_copy_is_closed_when_another_source_delivers_the_job(self):
        self.queue_copies()
        self.telegram.side_effect = [False, True]
        main.send_queued_jobs(self.db)
        self.assertCountEqual(self.db.sent, ["https://a/1", "https://b/1"])
        self.assertEqual(self.db.count(Collection.QUEUED_JOBS), 0)
        self.assertEqual(main._falhas_envio, [])

    def test_refused_copy_stays_queued_when_it_cannot_be_saved(self):
        self.queue_copies()
        self.telegram.side_effect = [False, True]
        save = self.db.mark_sent

        def mark_sent(link, published, title):
            if link == "https://a/1":
                raise StoreError("down")
            save(link, published, title)

        with mock.patch.object(self.db, "mark_sent", side_effect=mark_sent):
            main.send_queued_jobs(self.db)
        self.assertEqual([job.link for job in self.db.queued_jobs()], ["https://a/1"])
        self.assertEqual(main._falhas_envio, [])
        self.assertEqual(main._avisos, [(Source.BOT, main.ALERT_DUPLICATE_NOT_SAVED.format(title="Dev Flutter"))])

    def test_refused_job_without_company_is_not_closed_by_an_equal_title(self):
        self.queue_copies(company="")
        self.telegram.side_effect = [False, True]
        main.send_queued_jobs(self.db)
        self.assertEqual([job.link for job in self.db.queued_jobs()], ["https://a/1"])
        self.assertEqual(len(main._falhas_envio), 1)

    def test_refused_queued_job_stays_queued(self):
        with mock.patch.object(main, "_queue_jobs", True):
            self.send()
        self.telegram.return_value = False
        main.send_queued_jobs(self.db)
        self.assertEqual(self.db.count(Collection.QUEUED_JOBS), 1)


class EnviarAvisosStoreTest(StoreAlertTestCase):
    def test_every_source_goes_in_one_message(self):
        main.anotar_avisos(Source.GUPY, ["FLUTTER: a Gupy recusou a busca (403)."])
        main.anotar_avisos(Source.WEB, ["FLUTTER: a Brave não respondeu."])
        self.flush()
        self.telegram.assert_called_once()
        alert = self.telegram.call_args.args[0]
        self.assertIn("<b>GUPY</b>\n• FLUTTER: a Gupy recusou a busca (403).", alert)
        self.assertIn("<b>WEB</b>\n• FLUTTER: a Brave não respondeu.", alert)
        self.assertEqual(self.pending(), [])

    def test_nothing_is_sent_without_problems(self):
        self.flush()
        self.telegram.assert_not_called()

    def test_waits_the_interval_and_sends_everything_together(self):
        main.anotar_avisos(Source.GUPY, ["erro 1"])
        self.flush(NOW)
        main.anotar_avisos(Source.LINKEDIN, ["erro 2"])
        self.flush(NOW + timedelta(minutes=main.INTERVALO_AVISOS_MIN - 1))
        self.telegram.assert_not_called()
        self.assertEqual(self.pending(), [(Source.LINKEDIN.api_value, "erro 2")])

        main.anotar_avisos(Source.WEB, ["erro 3"])
        self.flush(NOW + timedelta(minutes=main.INTERVALO_AVISOS_MIN))
        alert = self.telegram.call_args.args[0]
        self.assertIn("erro 2", alert)
        self.assertIn("erro 3", alert)
        self.assertEqual(self.pending(), [])

    def test_failed_alert_is_kept_for_the_next_one(self):
        self.telegram.return_value = False
        main.anotar_avisos(Source.GUPY, ["erro 1"])
        self.flush(NOW)
        self.assertEqual(self.pending(), [(Source.GUPY.api_value, "erro 1")])
        self.telegram.return_value = True
        self.flush(NOW + timedelta(minutes=1))  # nothing was sent, so no interval to wait
        self.assertIn("erro 1", self.telegram.call_args.args[0])

    def test_interval_is_measured_in_utc(self):
        main.anotar_avisos(Source.GUPY, ["erro 1"])
        self.flush()  # real clock, as in a run
        self.assertEqual(self.db.last_alert_at().utcoffset(), timedelta(0))

    def test_problems_stay_in_memory_when_the_database_fails(self):
        main.anotar_avisos(Source.GUPY, ["erro 1"])
        self.db.fail_with = StoreError("database is down")
        with self.assertRaises(StoreError):
            main.enviar_avisos(self.db, agora=NOW)
        self.assertEqual(main._avisos, [(Source.GUPY, "erro 1")])

    def test_repeated_problem_is_counted_not_repeated(self):
        main.anotar_avisos(Source.LINKEDIN, ["recusou (429)."] * 3)
        self.flush()
        alert = self.telegram.call_args.args[0]
        self.assertEqual(alert.count("recusou (429)."), 1)
        self.assertIn("recusou (429). (3x)", alert)

    def test_long_alert_is_cut_before_telegram_limit(self):
        main.anotar_avisos(Source.INHIRE, [f"empresa {i} " + "x" * 100 for i in range(100)])
        self.flush()
        alert = self.telegram.call_args.args[0]
        self.assertLessEqual(len(alert), main.TAMANHO_MAX_AVISO + 50)
        self.assertRegex(alert, r"… e mais \d+ problemas\.$")

    def test_unknown_source_label_becomes_a_generic_source(self):
        self.db.add_alerts([("not_a_source", "erro 1")])
        self.flush()
        self.assertIn("FONTE DESCONHECIDA", self.telegram.call_args.args[0])

    def test_only_the_alerts_that_were_sent_are_deleted(self):
        main.anotar_avisos(Source.GUPY, ["erro 1"])

        def send_and_save_more(message):
            self.db.add_alerts([(Source.WEB.api_value, "erro novo")])
            return True
        self.telegram.side_effect = send_and_save_more
        self.flush(NOW)
        self.assertEqual(self.pending(), [(Source.WEB.api_value, "erro novo")])


class SourceErrorsStoreTest(StoreAlertTestCase):
    def test_gupy_http_error_is_noted(self):
        with mock.patch.object(main, "FILTROS_GUPY", [{"nome": "FLUTTER", "params": {}}]), \
             mock.patch.object(main.requests, "get", return_value=response(403)):
            main.buscar_vagas_gupy(self.db)
        self.assertEqual(main._avisos, [(Source.GUPY, "FLUTTER: a Gupy recusou a busca (403).")])

    def test_network_error_is_noted_as_no_answer(self):
        with mock.patch.object(main, "FILTROS_GUPY", [{"nome": "FLUTTER", "params": {}}]), \
             mock.patch.object(main.requests, "get", side_effect=main.requests.Timeout("slow")):
            main.buscar_vagas_gupy(self.db)
        self.assertEqual(main._avisos, [(Source.GUPY, "FLUTTER: o site não respondeu.")])

    def test_gupy_title_is_escaped(self):
        vaga = {"jobUrl": "https://acme.gupy.io/jobs/1?a=1&b=2", "name": "Dev Flutter <Pleno> & Mobile",
                "careerPageName": "Acme", "publishedDate": datetime.now().strftime("%Y-%m-%dT%H:%M:%S")}
        with mock.patch.object(main, "FILTROS_GUPY", [{"nome": "FLUTTER", "params": {}}]), \
             mock.patch.object(main.requests, "get",
                               side_effect=[response(json_data={"data": [vaga]}), response(json_data={"data": []})]):
            main.buscar_vagas_gupy(self.db)
        message = self.telegram.call_args.args[0]
        self.assertIn("Dev Flutter &lt;Pleno&gt; &amp; Mobile", message)
        self.assertIn("href='https://acme.gupy.io/jobs/1?a=1&amp;b=2'", message)

    def test_gupy_pages_advance_by_the_configured_limit(self):
        now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        page = lambda n: response(json_data={"data": [
            {"jobUrl": f"https://acme.gupy.io/jobs/{n}", "name": f"Dev Flutter {n}", "careerPageName": "Acme",
             "publishedDate": now}]})
        with mock.patch.object(main, "FILTROS_GUPY", [{"nome": "FLUTTER", "params": {"limit": 15}}]), \
             mock.patch.object(main.requests, "get",
                               side_effect=[page(1), page(2), response(json_data={"data": []})]) as get:
            main.buscar_vagas_gupy(self.db)
        offsets = [call.kwargs["params"]["offset"] for call in get.call_args_list]
        self.assertEqual(offsets, [0, 15, 30])

    def test_linkedin_retries_with_growing_pauses_until_allowed(self):
        with mock.patch.object(main, "FILTROS_LINKEDIN", [{"nome": "FLUTTER", "params": {}}]), \
             mock.patch.object(main, "PAGINAS_LINKEDIN", 1), \
             mock.patch.object(main.requests, "get", side_effect=[response(429), response(200)]) as get:
            main.buscar_vagas_linkedin(self.db)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(self.sleep.call_args_list, [mock.call(main.PAUSAS_NOVA_TENTATIVA_LINKEDIN[0])])
        self.assertEqual(main._avisos, [])

    def test_linkedin_still_limited_after_retry_is_noted(self):
        with mock.patch.object(main, "FILTROS_LINKEDIN", [{"nome": "FLUTTER", "params": {}}]), \
             mock.patch.object(main.requests, "get", return_value=response(429)) as get:
            main.buscar_vagas_linkedin(self.db)
        self.assertEqual(get.call_count, 1 + len(main.PAUSAS_NOVA_TENTATIVA_LINKEDIN))
        self.assertEqual(self.sleep.call_args_list, [mock.call(p) for p in main.PAUSAS_NOVA_TENTATIVA_LINKEDIN])
        self.assertEqual(main._avisos, [(Source.LINKEDIN, "FLUTTER: o LinkedIn recusou a busca (429).")])

    def test_linkedin_posts_brave_refusal_is_noted(self):
        def refuse(api_key, query, pages, errors, excluded_terms):
            errors.append("código 429")
            return []
        with mock.patch.object(main, "BRAVE_API_KEY", "key"), \
             mock.patch.object(main, "LINKEDIN_LI_AT", None), \
             mock.patch.object(main, "FILTROS_POSTS_LINKEDIN", [{"nome": "POSTS", "termo": "flutter"}]), \
             mock.patch.object(main.linkedin_posts, "search_posts", side_effect=refuse):
            main.buscar_posts_linkedin(self.db)
        self.assertEqual(main._avisos, [(Source.LINKEDIN_POSTS, "POSTS: a Brave recusou a busca (código 429).")])

    def test_web_errors_are_noted(self):
        def fail(db, **kw):
            kw["errors"].append("FLUTTER: a Brave não respondeu.")
        with mock.patch.object(main.web_search, "search_jobs", side_effect=fail):
            main.buscar_vagas_web(self.db)
        self.assertEqual(main._avisos, [(Source.WEB, "FLUTTER: a Brave não respondeu.")])

    def test_unexpected_error_is_noted_and_does_not_raise(self):
        with mock.patch.object(main, "FILTROS_GUPY", None):
            main.buscar_vagas_gupy(self.db)
        self.assertIn("A varredura parou no meio por um erro inesperado", main._avisos[0][1])


class MainStoreTest(StoreAlertTestCase):
    def run_main(self, argv=(), **patches):
        sources = {name: mock.DEFAULT for name in main.SOURCE_FUNCTIONS.values()}
        sources.update(patches)
        with mock.patch.multiple(main, TOKEN="t", CHAT_ID="c", **sources) as mocks:
            main.main(argv)
        return mocks

    def test_database_error_is_alerted_directly_and_stops_the_run(self):
        self.db.fail_with = StoreError("PocketBase is down")
        with mock.patch.object(main, "from_env", return_value=self.db):
            mocks = self.run_main()
        mocks["buscar_vagas_gupy"].assert_not_called()
        self.assertIn("PocketBase is down", self.telegram.call_args.args[0])

    def test_unreachable_database_is_left_to_another_runner_without_alert(self):
        self.db.fail_with = StoreError("PocketBase is down")
        # --source turns queueing on for the rest of the process
        with mock.patch.object(main, "_queue_jobs", main._queue_jobs), \
             mock.patch.object(main, "from_env", return_value=self.db), \
             self.assertRaises(SystemExit) as exit_:
            self.run_main(["--source", "gupy", "--defer-unreachable"])
        self.assertEqual(exit_.exception.code, main.EXIT_STORE_UNREACHABLE)
        self.telegram.assert_not_called()

    def test_refused_login_is_alerted_even_when_deferring(self):
        self.db.fail_with = StoreError("refused", StoreFailure.LOGIN_REFUSED)
        with mock.patch.object(main, "_queue_jobs", main._queue_jobs), \
             mock.patch.object(main, "from_env", return_value=self.db):
            mocks = self.run_main(["--source", "gupy", "--defer-unreachable"])
        mocks["buscar_vagas_gupy"].assert_not_called()
        self.assertIn("refused", self.telegram.call_args.args[0])

    def test_missing_settings_stop_the_run(self):
        with mock.patch.object(main, "from_env", side_effect=StoreError("no URL")):
            self.run_main()
        self.assertIn("no URL", self.telegram.call_args.args[0])

    def test_alert_storage_error_sends_this_run_problems_directly(self):
        main.anotar_avisos(Source.GUPY, ["erro 1"])
        self.db.fail_with = None
        with mock.patch.object(main, "from_env", return_value=self.db):
            self.run_main(enviar_avisos=mock.Mock(side_effect=StoreError("database is locked")))
        alert = self.telegram.call_args.args[0]
        self.assertIn("erro 1", alert)
        self.assertIn("database is locked", alert)

    def test_missing_beautifulsoup_is_alerted_once(self):
        with mock.patch.object(main, "from_env", return_value=self.db):
            self.run_main(BS4_DISPONIVEL=False, enviar_avisos=mock.DEFAULT)
        self.assertEqual(main._avisos, [(Source.BOT, main.AVISO_SEM_BS4)])

    def test_connect_is_called_before_the_scan(self):
        with mock.patch.object(main, "from_env", return_value=self.db):
            self.run_main(["--send-alerts"])
        self.assertTrue(self.db.connected)

    def test_queue_failure_is_noted_and_the_run_goes_on(self):
        with mock.patch.object(main, "from_env", return_value=self.db), \
             mock.patch.object(main, "send_queued_jobs", side_effect=StoreError("down")):
            self.run_main(["--send-jobs"])
        self.assertEqual([a.label for a in self.db.pending_alerts()], [Source.BOT.api_value])


class ProxyModesTest(StoreAlertTestCase):
    """--check-proxy, --send-now and the REQUIRE_SCRAPER_PROXY guard."""

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, main, "_queue_jobs", False)
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(main.ENV_REQUIRE_SCRAPER_PROXY, None)

    def run_main(self, argv, proxy="socks5h://127.0.0.1:40000", **patches):
        sources = {name: mock.DEFAULT for name in main.SOURCE_FUNCTIONS.values()}
        sources.update(patches)
        with mock.patch.object(main, "from_env", return_value=self.db), \
             mock.patch.object(main, "SCRAPER_PROXY", proxy), \
             mock.patch.multiple(main, TOKEN="t", CHAT_ID="c", **sources) as mocks:
            return main.main(argv), mocks

    def alert_texts(self):
        return [a.text for a in self.db.pending_alerts()]

    def test_check_proxy_with_empty_proxy_alerts_and_exits_78(self):
        code, mocks = self.run_main(["--check-proxy"], proxy="")
        self.assertEqual(code, main.EXIT_PROXY_DOWN)
        self.assertEqual(self.alert_texts(), [main.AVISO_WARP_FORA])
        mocks["buscar_vagas_gupy"].assert_not_called()

    def test_check_proxy_with_warp_down_alerts_and_exits_78(self):
        with mock.patch.object(main, "warp_is_on", return_value=False):
            code, _ = self.run_main(["--check-proxy"])
        self.assertEqual(code, main.EXIT_PROXY_DOWN)
        self.assertEqual(self.alert_texts(), [main.AVISO_WARP_FORA])

    def test_check_proxy_with_warp_on_exits_0_without_alert(self):
        with mock.patch.object(main, "warp_is_on", return_value=True):
            code, mocks = self.run_main(["--check-proxy"])
        self.assertEqual(code, 0)
        self.assertEqual(self.alert_texts(), [])
        mocks["buscar_vagas_gupy"].assert_not_called()

    def test_send_now_sends_each_job_and_does_not_queue(self):
        def find_job(db):
            main.registrar_e_enviar(db, "https://a/1", "Dev Flutter", "Acme", "01/10", "msg", Source.GUPY)

        self.run_main(["--source", "gupy", "--send-now"], buscar_vagas_gupy=find_job)
        self.telegram.assert_called_once_with("msg")
        self.assertEqual(self.db.queued_jobs(), [])
        self.assertTrue(self.db.is_sent("https://a/1"))

    def test_source_without_send_now_still_queues(self):
        def find_job(db):
            main.registrar_e_enviar(db, "https://a/1", "Dev Flutter", "Acme", "01/10", "msg", Source.GUPY)

        self.run_main(["--source", "gupy"], buscar_vagas_gupy=find_job)
        self.telegram.assert_not_called()
        self.assertEqual([j.link for j in self.db.queued_jobs()], ["https://a/1"])

    def test_same_job_queued_by_two_sources_goes_out_once(self):
        def finder(link, source):
            return lambda db: main.registrar_e_enviar(db, link, "Dev Flutter", "Acme", "01/10", "msg", source)

        self.run_main(["--source", "gupy"], buscar_vagas_gupy=finder("https://a/1", Source.GUPY))
        self.run_main(["--source", "remotar"], buscar_vagas_remotar=finder("https://b/1", Source.REMOTAR))
        self.telegram.assert_not_called()
        main._enviados_sessao.clear()
        self.run_main(["--send-jobs"])
        self.telegram.assert_called_once_with("msg")
        self.assertEqual(self.db.queued_jobs(), [])

    def test_send_now_needs_source(self):
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            main.parse_args(["--send-now"])

    def test_required_proxy_empty_exits_78_without_running_the_source(self):
        os.environ[main.ENV_REQUIRE_SCRAPER_PROXY] = "true"
        with self.assertRaises(SystemExit) as exit_:
            self.run_main(["--source", "gupy", "--send-now"], proxy="")
        self.assertEqual(exit_.exception.code, main.EXIT_PROXY_DOWN)
        self.assertEqual(self.alert_texts(), [])

    def test_not_required_runs_without_proxy(self):
        os.environ[main.ENV_REQUIRE_SCRAPER_PROXY] = "TRUE"
        _, mocks = self.run_main(["--source", "gupy", "--send-now"], proxy="")
        mocks["buscar_vagas_gupy"].assert_called_once()


class SessionDedupTest(StoreAlertTestCase):
    def send(self, link, company="Acme"):
        main.registrar_e_enviar(self.db, link, "Dev Flutter", company, "01/10", "msg " + link, Source.GUPY)

    def test_refused_job_does_not_block_the_copy_from_another_source(self):
        self.telegram.side_effect = [False, True]
        self.send("https://a/1")
        self.send("https://b/1")
        self.assertEqual(self.telegram.call_count, 2)
        self.assertFalse(self.db.is_sent("https://a/1"))
        self.assertTrue(self.db.is_sent("https://b/1"))

    def test_refused_copy_is_not_saved_either(self):
        self.telegram.return_value = False
        self.send("https://a/1")
        self.send("https://b/1")
        self.assertFalse(self.db.is_sent("https://a/1"))
        self.assertFalse(self.db.is_sent("https://b/1"))

    def test_jobs_without_company_are_deduplicated_only_by_link(self):
        for company in ("", "   ", UNKNOWN_COMPANY, None):
            with self.subTest(company=company):
                main._enviados_sessao.clear()
                self.telegram.reset_mock()
                self.send(f"https://a/{company}", company)
                self.send(f"https://b/{company}", company)
                self.assertEqual(self.telegram.call_count, 2)

    def test_same_link_without_company_goes_once(self):
        self.send("https://a/1", UNKNOWN_COMPANY)
        self.send("https://a/1", UNKNOWN_COMPANY)
        self.assertEqual(self.telegram.call_count, 1)

    def test_jobs_with_company_are_still_deduplicated(self):
        self.send("https://a/1")
        self.send("https://b/1")
        self.assertEqual(self.telegram.call_count, 1)


class StartupExitCodeTest(StoreAlertTestCase):
    def run_main(self, argv=(), token="t", chat="c", **store_patch):
        with mock.patch.object(main, "from_env", **(store_patch or {"return_value": self.db})), \
             mock.patch.multiple(main, TOKEN=token, CHAT_ID=chat):
            return main.main(list(argv))

    def test_missing_token_or_chat_exits_with_error(self):
        for token, chat in ((None, "c"), ("t", None)):
            with self.subTest(token=token, chat=chat):
                self.assertEqual(self.run_main(["--check-proxy"], token=token, chat=chat),
                                 main.EXIT_MISSING_CREDENTIALS)
        self.assertNotIn(main.EXIT_MISSING_CREDENTIALS, (0, main.EXIT_PROXY_DOWN, main.EXIT_STORE_UNREACHABLE))

    def test_store_that_does_not_open_exits_with_error_and_alerts(self):
        code = self.run_main(["--check-proxy"], side_effect=StoreError("down", StoreFailure.UNAVAILABLE))
        self.assertEqual(code, main.EXIT_STORE_FAILED)
        self.assertNotIn(main.EXIT_STORE_FAILED, (0, main.EXIT_PROXY_DOWN, main.EXIT_STORE_UNREACHABLE))
        self.telegram.assert_called_once()

    def test_unreachable_store_still_exits_75_when_deferred(self):
        with self.assertRaises(SystemExit) as exit_:
            self.run_main(["--source", "gupy", "--defer-unreachable"],
                          side_effect=StoreError("down", StoreFailure.UNAVAILABLE))
        self.assertEqual(exit_.exception.code, main.EXIT_STORE_UNREACHABLE)
        self.telegram.assert_not_called()


if __name__ == "__main__":
    unittest.main()
