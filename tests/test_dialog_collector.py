from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from hidden_service_miner.dialog_collector import (
    ALL_QUESTIONS_LIST_PATH,
    collect_question_links_from_blog_html,
    collect_dialog_question_urls,
    derive_bootstrap_count,
    extract_blog_ids_from_home_html,
    parse_question_page,
)


HOME_HTML = """
<html><body>
<a href="/blogs/786432/welcome">Blog A</a>
<a href="/blogs/123456/welcome">Blog B</a>
<a href="/blogs/786432/welcome">Blog A duplicate</a>
</body></html>
"""


BLOG_HTML = """
<html><body>
<a href="/blogs/all-questions/763398">Question 763398</a>
<a href="/blogs/all-questions/763257">Question 763257</a>
<a href="/blogs/all-questions/763398">Question 763398 duplicate</a>
</body></html>
"""


QUESTION_HTML = """
<html><body>
<h5><strong>Қыдырәлі Д. Қ.</strong></h5>
<h4><small><strong>ҚР Мәдениет және ақпарат министрі</strong></small></h4>
<div class="b-question">
    <p>Прошу разъяснить, считается ли гражданин молодежью до достижения 36 лет.</p>
    <ul class="blog-info">
        <li data-toggle="tooltip" title="Өтініш қалдырушы"><i class="fa fa-user"></i> Арестов Олег</li>
        <li data-toggle="tooltip" title="Өтініш санаты"><i class="fa fa-tags"></i> Мемлекеттік органдардың жұмысы туралы(мемлекеттік қызмет көрсету)</li>
        <li data-toggle="tooltip" title="Өтініш қалдыру күні"><i class="fa fa-calendar"></i> 12.01.2023</li>
        <li data-toggle="tooltip" title="Қараулар саны"><i class="fa fa-eye"></i> 163</li>
        <li data-toggle="tooltip" title="Өтініш нөмірі">Өтініш нөмірі<strong> 763398</strong></li>
    </ul>
</div>
<div class="row" id="answers">
    <div class="col-md-11 col-md-offset-1 blog-item">
        <h4 style="margin-bottom: 10px">Жауаптар (1)</h4>
        <div class="comments margin-bottom-15">
            <div class="media">
                <div class="media-body">
                    <div class="media-heading">
                        <p><strong>Қыдырәлі Д. Қ.</strong><span> 23.01.2023, 04:20</span></p>
                    </div>
                    <p>Министерство рассмотрело обращение и сообщает следующее.</p>
                </div>
            </div>
        </div>
    </div>
</div>
</body></html>
"""


class DialogCollectorTests(unittest.TestCase):
    def test_extract_blog_ids_from_home_html(self) -> None:
        self.assertEqual(extract_blog_ids_from_home_html(HOME_HTML), ["123456", "786432"])

    def test_collect_question_links_from_blog_html(self) -> None:
        self.assertEqual(
            collect_question_links_from_blog_html(BLOG_HTML, base_url="https://dialog.egov.kz"),
            [
                "https://dialog.egov.kz/blogs/all-questions/763398",
                "https://dialog.egov.kz/blogs/all-questions/763257",
            ],
        )

    @patch("hidden_service_miner.dialog_collector._session")
    @patch("hidden_service_miner.dialog_collector._fetch_text")
    def test_collect_dialog_question_urls_reads_latest_pages_from_all_questions_listing(self, fetch_text: Mock, session_factory: Mock) -> None:
        session_factory.return_value = Mock()
        fetch_text.side_effect = [
            BLOG_HTML,
            """
            <html><body>
            <a href="/blogs/all-questions/763399">Question 763399</a>
            <a href="/blogs/all-questions/763398">Question 763398 duplicate</a>
            </body></html>
            """,
        ]

        urls = collect_dialog_question_urls(limit=3, base_url="https://dialog.egov.kz")

        self.assertEqual(
            urls,
            [
                "https://dialog.egov.kz/blogs/all-questions/763399",
                "https://dialog.egov.kz/blogs/all-questions/763398",
                "https://dialog.egov.kz/blogs/all-questions/763257",
            ],
        )
        self.assertEqual(
            fetch_text.call_args_list[0].args[1],
            f"https://dialog.egov.kz{ALL_QUESTIONS_LIST_PATH}?page=1",
        )
        self.assertEqual(
            fetch_text.call_args_list[1].args[1],
            f"https://dialog.egov.kz{ALL_QUESTIONS_LIST_PATH}?page=2",
        )

    def test_parse_question_page(self) -> None:
        record = parse_question_page(
            QUESTION_HTML,
            page_url="https://dialog.egov.kz/blogs/all-questions/763398",
            captured_at="2026-03-28T03:00:00+00:00",
        )

        self.assertEqual(record.external_case_id, "763398")
        self.assertEqual(record.submitted_at, "12.01.2023")
        self.assertEqual(record.agency_name, "ҚР Мәдениет және ақпарат министрі")
        self.assertEqual(record.status, "resolved")
        self.assertEqual(record.source_system, "dialog.egov.kz")
        self.assertEqual(record.metadata["answer_date"], "23.01.2023, 04:20")
        self.assertTrue(record.metadata["has_answer"])
        self.assertEqual(record.metadata["agency_person"], "Қыдырәлі Д. Қ.")
        self.assertEqual(record.metadata["source_url"], "https://dialog.egov.kz/blogs/all-questions/763398")

    def test_derive_bootstrap_count_uses_bootstrap_first_then_hourly(self) -> None:
        self.assertEqual(derive_bootstrap_count(has_existing_runs=False, bootstrap_count=400, hourly_count=100), 400)
        self.assertEqual(derive_bootstrap_count(has_existing_runs=True, bootstrap_count=400, hourly_count=100), 100)


if __name__ == "__main__":
    unittest.main()
