"""Unit tests for the LinkedIn 429 backoff in linkedin_jobs.py (run through main.py).

Run: python -m unittest discover -s tests -v
"""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import linkedin_jobs  # noqa: E402
import main  # noqa: E402
from test_alerts import AlertTestCase, response  # noqa: E402
from test_alerts import StoreAlertTestCase  # noqa: E402
from store import Source  # noqa: E402

SQLITE_REMOVED = "SQLite was replaced by the PocketBase store: the *StoreTest classes cover this"

PAUSES = main.PAUSAS_NOVA_TENTATIVA_LINKEDIN
FILTER = [{"nome": "FLUTTER", "params": {}}]
LIMIT_WARNING = ("LINKEDIN", "FLUTTER: o LinkedIn recusou a busca (429).")
STORE_LIMIT_WARNING = (Source.LINKEDIN, "FLUTTER: o LinkedIn recusou a busca (429).")


def limited(retry_after=None):
    resp = response(429)
    resp.headers = {} if retry_after is None else {"Retry-After": retry_after}
    return resp


def linkedin_page(*titles):
    cards = "".join(
        '<div class="base-card"><h3 class="base-search-card__title">' + t + '</h3>'
        '<h4 class="base-search-card__subtitle">Acme</h4>'
        '<a href="https://br.linkedin.com/jobs/view/' + t.replace(" ", "-") + '">x</a>'
        '<time datetime="2026-10-20"></time></div>'
        for t in titles
    )
    resp = response(200)
    resp.text = cards
    return resp


@unittest.skip(SQLITE_REMOVED)
class LinkedinBackoffTest(AlertTestCase):
    def run_linkedin(self, side_effect=None, return_value=None, pages=1, filters=FILTER):
        kwargs = {"side_effect": side_effect} if side_effect is not None else {"return_value": return_value}
        with mock.patch.object(main, "FILTROS_LINKEDIN", filters), \
             mock.patch.object(main, "PAGINAS_LINKEDIN", pages), \
             mock.patch.object(main.requests, "get", **kwargs) as get:
            main.buscar_vagas_linkedin(self.conn, self.cursor)
        return get

    def sleeps(self):
        return [call.args[0] for call in self.sleep.call_args_list]

    def test_linkedin_succeeds_on_last_retry(self):
        get = self.run_linkedin([response(429)] * 3 + [response(200)])
        self.assertEqual(get.call_count, 4)
        self.assertEqual(self.sleeps(), list(PAUSES))
        self.assertEqual(main._avisos, [])

    def test_linkedin_uses_retry_after_header(self):
        self.run_linkedin([limited("5"), response(200)])
        self.assertEqual(self.sleep.call_args_list, [mock.call(5)])
        self.assertEqual(main._avisos, [])

    def test_linkedin_caps_or_ignores_invalid_retry_after(self):
        cases = {"600": max(PAUSES), "Wed, 21 Oct 2026 07:28:00 GMT": PAUSES[0], "-3": PAUSES[0], "²": PAUSES[0]}
        for header, expected in cases.items():
            with self.subTest(header=header):
                self.sleep.reset_mock()
                main._avisos.clear()
                self.run_linkedin([limited(header), response(200)])
                self.assertEqual(self.sleep.call_args_list, [mock.call(expected)])
                self.assertEqual(main._avisos, [])

    def test_linkedin_accepts_zero_retry_after(self):
        get = self.run_linkedin([limited("0"), response(200)])
        self.assertEqual(get.call_count, 2)
        self.assertEqual(self.sleep.call_args_list, [mock.call(0)])

    def test_linkedin_other_error_is_not_retried(self):
        get = self.run_linkedin(return_value=response(500))
        self.assertEqual(get.call_count, 1)
        self.sleep.assert_not_called()
        self.assertEqual(main._avisos, [("LINKEDIN", "FLUTTER: o LinkedIn recusou a busca (500).")])

    def test_linkedin_pauses_between_pages(self):
        self.run_linkedin([linkedin_page("Dev Flutter " + str(n)) for n in (1, 2, 3)], pages=3)
        job, page = main.PAUSA_ENTRE_VAGAS, main.PAUSA_ENTRE_PAGINAS_LINKEDIN
        self.assertEqual(self.sleeps(), [job, page, job, page, job])
        self.assertEqual(self.telegram.call_count, 3)

    def test_linkedin_late_page_limit_keeps_earlier_jobs(self):
        pages = [linkedin_page("Dev Flutter 1"), linkedin_page("Dev Flutter 2")] + [response(429)] * 4
        get = self.run_linkedin(pages, pages=3)
        self.assertEqual(get.call_count, 6)
        self.assertEqual(self.cursor.execute("SELECT COUNT(*) FROM vagas_enviadas").fetchone()[0], 2)
        self.assertEqual(main._avisos, [LIMIT_WARNING])

    def test_linkedin_stops_retrying_when_total_pause_budget_is_spent(self):
        filters = FILTER + [{"nome": "MOBILE", "params": {}}]
        get = self.run_linkedin(return_value=limited(), filters=filters)
        self.assertEqual(get.call_count, 7)
        self.assertEqual(self.sleeps(), [*PAUSES, PAUSES[0], PAUSES[1]])
        self.assertLessEqual(sum(self.sleeps()), main.PAUSA_TOTAL_MAXIMA_LINKEDIN)
        self.assertEqual(len(main._avisos), 2)

    def test_linkedin_pause_equal_to_budget_still_waits(self):
        with mock.patch.object(main, "PAUSA_TOTAL_MAXIMA_LINKEDIN", PAUSES[0] + PAUSES[1]):
            get = self.run_linkedin([limited(), limited(), response(200)])
        self.assertEqual(self.sleeps(), [PAUSES[0], PAUSES[1]])
        self.assertEqual(get.call_count, 3)
        self.assertEqual(main._avisos, [])

    def test_linkedin_does_not_wait_when_budget_is_below_next_pause(self):
        with mock.patch.object(main, "PAUSA_TOTAL_MAXIMA_LINKEDIN", PAUSES[0] - 1):
            get = self.run_linkedin(return_value=limited())
        self.assertEqual(get.call_count, 1)
        self.sleep.assert_not_called()
        self.assertEqual(main._avisos, [LIMIT_WARNING])

    def test_linkedin_network_error_during_retry_is_noted_as_no_answer(self):
        self.run_linkedin([limited(), main.requests.Timeout("slow")])
        self.assertEqual(main._avisos, [("LINKEDIN", "FLUTTER: o site não respondeu.")])

    def test_linkedin_empty_page_stops_without_page_pause(self):
        get = self.run_linkedin(return_value=response(200))
        self.assertEqual(get.call_count, 1)
        self.sleep.assert_not_called()


class LinkedinBackoffStoreTest(StoreAlertTestCase):
    def run_linkedin(self, side_effect=None, return_value=None, pages=1, filters=FILTER):
        kwargs = {"side_effect": side_effect} if side_effect is not None else {"return_value": return_value}
        with mock.patch.object(main, "FILTROS_LINKEDIN", filters), \
             mock.patch.object(main, "PAGINAS_LINKEDIN", pages), \
             mock.patch.object(main.requests, "get", **kwargs) as get:
            main.buscar_vagas_linkedin(self.db)
        return get

    def sleeps(self):
        return [call.args[0] for call in self.sleep.call_args_list]

    def test_linkedin_succeeds_on_last_retry(self):
        get = self.run_linkedin([response(429)] * 3 + [response(200)])
        self.assertEqual(get.call_count, 4)
        self.assertEqual(self.sleeps(), list(PAUSES))
        self.assertEqual(main._avisos, [])

    def test_linkedin_uses_retry_after_header(self):
        self.run_linkedin([limited("5"), response(200)])
        self.assertEqual(self.sleep.call_args_list, [mock.call(5)])
        self.assertEqual(main._avisos, [])

    def test_linkedin_caps_or_ignores_invalid_retry_after(self):
        cases = {"600": max(PAUSES), "Wed, 21 Oct 2026 07:28:00 GMT": PAUSES[0], "-3": PAUSES[0], "²": PAUSES[0]}
        for header, expected in cases.items():
            with self.subTest(header=header):
                self.sleep.reset_mock()
                main._avisos.clear()
                self.run_linkedin([limited(header), response(200)])
                self.assertEqual(self.sleep.call_args_list, [mock.call(expected)])
                self.assertEqual(main._avisos, [])

    def test_linkedin_accepts_zero_retry_after(self):
        get = self.run_linkedin([limited("0"), response(200)])
        self.assertEqual(get.call_count, 2)
        self.assertEqual(self.sleep.call_args_list, [mock.call(0)])

    def test_linkedin_other_error_is_not_retried(self):
        get = self.run_linkedin(return_value=response(500))
        self.assertEqual(get.call_count, 1)
        self.sleep.assert_not_called()
        self.assertEqual(main._avisos, [(Source.LINKEDIN, "FLUTTER: o LinkedIn recusou a busca (500).")])

    def test_linkedin_pauses_between_pages(self):
        self.run_linkedin([linkedin_page("Dev Flutter " + str(n)) for n in (1, 2, 3)], pages=3)
        job, page = main.PAUSA_ENTRE_VAGAS, main.PAUSA_ENTRE_PAGINAS_LINKEDIN
        self.assertEqual(self.sleeps(), [job, page, job, page, job])
        self.assertEqual(self.telegram.call_count, 3)

    def test_linkedin_late_page_limit_keeps_earlier_jobs(self):
        pages = [linkedin_page("Dev Flutter 1"), linkedin_page("Dev Flutter 2")] + [response(429)] * 4
        get = self.run_linkedin(pages, pages=3)
        self.assertEqual(get.call_count, 6)
        self.assertEqual(len(self.db.sent), 2)
        self.assertEqual(main._avisos, [STORE_LIMIT_WARNING])

    def test_linkedin_stops_retrying_when_total_pause_budget_is_spent(self):
        filters = FILTER + [{"nome": "MOBILE", "params": {}}]
        get = self.run_linkedin(return_value=limited(), filters=filters)
        self.assertEqual(get.call_count, 7)
        self.assertEqual(self.sleeps(), [*PAUSES, PAUSES[0], PAUSES[1]])
        self.assertLessEqual(sum(self.sleeps()), main.PAUSA_TOTAL_MAXIMA_LINKEDIN)
        self.assertEqual(len(main._avisos), 2)

    def test_linkedin_pause_equal_to_budget_still_waits(self):
        with mock.patch.object(main, "PAUSA_TOTAL_MAXIMA_LINKEDIN", PAUSES[0] + PAUSES[1]):
            get = self.run_linkedin([limited(), limited(), response(200)])
        self.assertEqual(self.sleeps(), [PAUSES[0], PAUSES[1]])
        self.assertEqual(get.call_count, 3)
        self.assertEqual(main._avisos, [])

    def test_linkedin_does_not_wait_when_budget_is_below_next_pause(self):
        with mock.patch.object(main, "PAUSA_TOTAL_MAXIMA_LINKEDIN", PAUSES[0] - 1):
            get = self.run_linkedin(return_value=limited())
        self.assertEqual(get.call_count, 1)
        self.sleep.assert_not_called()
        self.assertEqual(main._avisos, [STORE_LIMIT_WARNING])

    def test_linkedin_network_error_during_retry_is_noted_as_no_answer(self):
        self.run_linkedin([limited(), main.requests.Timeout("slow")])
        self.assertEqual(main._avisos, [(Source.LINKEDIN, "FLUTTER: o site não respondeu.")])

    def test_linkedin_empty_page_stops_without_page_pause(self):
        get = self.run_linkedin(return_value=response(200))
        self.assertEqual(get.call_count, 1)
        self.sleep.assert_not_called()


class LinkedinDailySearchTest(StoreAlertTestCase):
    DAILY = [{"nome": "MOBILE", "params": {}, "diaria": "linkedin_mobile"}]

    def run_linkedin(self, status=200):
        with mock.patch.object(main, "FILTROS_LINKEDIN", self.DAILY), \
             mock.patch.object(main, "PAGINAS_LINKEDIN", 1), \
             mock.patch.object(main.requests, "get", return_value=self.page(status)) as get:
            main.buscar_vagas_linkedin(self.db)
        return get.call_count

    def page(self, status):
        return linkedin_page("Dev Flutter 1") if status == 200 else response(status)

    def test_runs_only_once_a_day_after_succeeding(self):
        self.assertEqual(self.run_linkedin(), 1)
        self.assertEqual(self.run_linkedin(), 0)

    def test_empty_first_page_is_a_failure_and_is_tried_again(self):
        with mock.patch.object(self, "page", return_value=response(200)):
            self.assertEqual(self.run_linkedin(), 1)
        self.assertIsNone(self.db.brave_searched_at("linkedin_mobile"))
        self.assertEqual(main._avisos,
                         [(Source.LINKEDIN, "MOBILE: o LinkedIn não mostrou nenhuma vaga. Tento de novo depois.")])
        self.assertEqual(self.run_linkedin(), 1)

    def test_empty_later_page_still_marks_the_day(self):
        with mock.patch.object(main, "FILTROS_LINKEDIN", self.DAILY), \
             mock.patch.object(main, "PAGINAS_LINKEDIN", 2), \
             mock.patch.object(main.requests, "get", side_effect=[linkedin_page("Dev Flutter 1"), response(200)]):
            main.buscar_vagas_linkedin(self.db)
        self.assertIsNotNone(self.db.brave_searched_at("linkedin_mobile"))
        self.assertEqual(main._avisos, [])

    def test_empty_first_page_of_a_non_daily_filter_does_not_alert(self):
        with mock.patch.object(main, "FILTROS_LINKEDIN", FILTER), \
             mock.patch.object(main.requests, "get", return_value=response(200)):
            main.buscar_vagas_linkedin(self.db)
        self.assertEqual(main._avisos, [])

    def test_refused_search_is_tried_again_in_the_next_round(self):
        self.run_linkedin(status=429)
        self.assertEqual(self.run_linkedin(), 1)

    def test_runs_again_on_the_next_day(self):
        self.db.set_brave_searched_at("linkedin_mobile", datetime.now(timezone.utc) - timedelta(days=1))
        self.assertEqual(self.run_linkedin(), 1)

    def test_day_follows_brasilia_time(self):
        # 02:00 UTC is still the previous day in Brasília
        self.db.set_brave_searched_at("linkedin_mobile", datetime(2026, 10, 21, 2, tzinfo=timezone.utc))
        self.assertFalse(linkedin_jobs.searched_today(self.db, "linkedin_mobile", datetime(2026, 10, 21, 12, tzinfo=timezone.utc)))
        self.assertTrue(linkedin_jobs.searched_today(self.db, "linkedin_mobile", datetime(2026, 10, 20, 12, tzinfo=timezone.utc)))

    def test_only_mobile_and_back_end_are_daily(self):
        self.assertEqual([f.get("diaria") for f in main.FILTROS_LINKEDIN], [None, "linkedin_mobile", "linkedin_backend"])
