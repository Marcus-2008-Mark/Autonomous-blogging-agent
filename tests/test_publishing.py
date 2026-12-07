import os
import re
import runpy
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("ADMIN_PASSWORD", "test-admin-password-1234")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-auto-blog-admin-123456")

import app
import blog_writer
import main
import post_store
import redirection_links
import topic_fetcher
import autonomous_agent
from editorial_agent import build_editorial_report


class PublishingTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        os.environ["DATA_DIR"] = self.temp_dir.name

    def test_editorial_agent_recommends_action_from_repeated_failures(self):
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        runs = [
            {
                "status": "failed",
                "scheduled_for": now.isoformat(),
                "message": "No new topic with usable external sources was available",
            },
            {
                "status": "failed",
                "scheduled_for": now.isoformat(),
                "message": "No new topic with usable external sources was available",
            },
            {
                "status": "published",
                "scheduled_for": now.isoformat(),
                "message": "Published successfully",
            },
        ]
        report = build_editorial_report(runs, 1, 3, now)
        self.assertEqual(report["completed_runs"], 3)
        self.assertEqual(report["published_runs"], 1)
        self.assertEqual(report["failed_runs"], 2)
        self.assertEqual(report["success_rate"], 33)
        self.assertEqual(
            report["recommendations"][0]["title"],
            "Investigate source availability",
        )
        self.assertEqual(report["top_failure_patterns"][0]["count"], 2)

    def test_editorial_agent_reports_when_history_is_not_yet_available(self):
        from datetime import datetime, timezone

        report = build_editorial_report([], 0, 3, datetime.now(timezone.utc))
        self.assertEqual(report["completed_runs"], 0)
        self.assertIsNone(report["success_rate"])
        self.assertEqual(
            report["recommendations"][0]["title"], "Collect a baseline"
        )

    def test_schedule_requires_three_unique_zero_padded_times(self):
        self.assertEqual(
            app.parse_posting_slots("08:00,14:00,20:00"),
            ("08:00", "14:00", "20:00"),
        )
        with self.assertRaises(ValueError):
            app.parse_posting_slots("08:00,14:00")
        with self.assertRaises(ValueError):
            app.parse_posting_slots("08:00,08:00,20:00")

    def test_scheduler_registers_all_three_daily_slots(self):
        class FakeScheduler:
            def __init__(self, timezone):
                self.timezone = timezone
                self.jobs = []
                self.started = False

            def add_job(self, function, **kwargs):
                self.jobs.append(kwargs)

            def get_jobs(self):
                return []

            def remove_job(self, job_id):
                return None

            def start(self):
                self.started = True

        scheduler_was_running = app.SCHEDULER_RUNNING
        previous_scheduler = app.SCHEDULER
        with patch.object(app, "BackgroundScheduler", FakeScheduler):
            scheduler = app.start_scheduler()

        try:
            self.assertTrue(scheduler.started)
            self.assertTrue(app.SCHEDULER_RUNNING)
            self.assertEqual(len(scheduler.jobs), 3)
            self.assertEqual(
                [job["id"] for job in scheduler.jobs],
                ["blog-post-0800", "blog-post-1400", "blog-post-2000"],
            )
            self.assertTrue(
                all(job["misfire_grace_time"] == 15 * 60 for job in scheduler.jobs)
            )
        finally:
            app.SCHEDULER_RUNNING = scheduler_was_running
            app.SCHEDULER = previous_scheduler

    def test_dashboard_only_mode_does_not_start_scheduler(self):
        with (
            patch.dict(
                os.environ,
                {
                    "DASHBOARD_ONLY": "true",
                    "PORT": "8123",
                    "AUTO_OPEN_BROWSER": "false",
                },
            ),
            patch.object(app, "start_scheduler") as start_scheduler,
            patch.object(app, "serve") as serve,
        ):
            app.run_server()

        start_scheduler.assert_not_called()
        serve.assert_called_once_with(
            app.app, host="127.0.0.1", port=8123, threads=8
        )

    def test_local_server_opens_dashboard_after_startup_delay(self):
        timer = Mock()
        with (
            patch.dict(
                os.environ,
                {
                    "DASHBOARD_ONLY": "true",
                    "PORT": "8124",
                    "AUTO_OPEN_BROWSER": "true",
                    "RENDER": "",
                },
            ),
            patch.object(app, "threading") as threading_module,
            patch.object(app, "serve") as serve,
        ):
            threading_module.Timer.return_value = timer
            app.run_server()

        threading_module.Timer.assert_called_once_with(
            1.0,
            app.webbrowser.open_new_tab,
            args=("http://127.0.0.1:8124/login",),
        )
        self.assertTrue(timer.daemon)
        timer.start.assert_called_once()
        serve.assert_called_once_with(
            app.app, host="127.0.0.1", port=8124, threads=8
        )

    def test_main_script_starts_dashboard_instead_of_immediate_publish(self):
        with patch("app.run_server") as run_server:
            runpy.run_path("main.py", run_name="__main__")

        run_server.assert_called_once()

    def test_agent_settings_and_notes_persist(self):
        post_store.update_agent_settings(
            daily_target=2,
            posting_slots=("07:00", "13:00", "19:00"),
        )
        self.assertEqual(
            post_store.get_agent_settings(("08:00", "14:00", "20:00")),
            {"daily_target": 2, "posting_slots": ("07:00", "13:00", "19:00")},
        )
        note_id = post_store.save_agent_note("Prioritize Super Eagles news.")
        self.assertGreater(note_id, 0)
        self.assertEqual(
            post_store.get_agent_notes()[0]["note"],
            "Prioritize Super Eagles news.",
        )

    def test_agent_daily_cap_applies_to_pending_and_published_topics(self):
        first_slot = "2026-11-12T08:00"
        second_slot = "2026-11-12Tagent-123"
        post_store.claim_run(first_slot, "2026-11-12T08:00:00+01:00")
        post_store.claim_run(second_slot, "2026-11-12T11:00:00+01:00")
        self.assertTrue(
            post_store.reserve_topic(
                "first sports topic", "First sports topic", first_slot, daily_target=1
            )
        )
        self.assertFalse(
            post_store.reserve_topic(
                "second sports topic", "Second sports topic", second_slot, daily_target=1
            )
        )

    def test_live_blogger_posts_count_toward_local_daily_cap(self):
        from zoneinfo import ZoneInfo

        posts = [
            {"published": "2026-11-14T23:30:00Z"},
            {"published": "2026-11-14T21:59:00Z"},
            {"published": "not-a-date"},
            {"published": None},
        ]
        self.assertEqual(
            main._count_posts_published_on(
                posts, "2026-11-15", ZoneInfo("Africa/Lagos")
            ),
            1,
        )

    def test_live_posts_block_topic_reservation_at_daily_target(self):
        slot = "2026-11-12T14:00"
        post_store.claim_run(slot, "2026-11-12T14:00:00+01:00")
        self.assertTrue(
            post_store.reserve_topic(
                "first pending topic",
                "First pending topic",
                slot,
                daily_target=3,
                live_published_today=2,
            )
        )
        self.assertFalse(
            post_store.reserve_topic(
                "second pending topic",
                "Second pending topic",
                slot,
                daily_target=3,
                live_published_today=2,
            )
        )

    def test_agent_action_allowlist_enforces_daily_cap_and_sports_only(self):
        too_many = autonomous_agent._execute_tool(
            "change_daily_target", {"posts": 5}
        )
        non_sports = autonomous_agent._execute_tool(
            "publish_sports_article", {"topic": "student job vacancy"}
        )
        unlisted = autonomous_agent._execute_tool("run_shell", {"command": "whoami"})
        self.assertFalse(too_many["ok"])
        self.assertFalse(non_sports["ok"])
        self.assertFalse(unlisted["ok"])
        self.assertIn("1 to 3", too_many["error"])
        self.assertIn("sports-news", non_sports["error"])

    def test_agent_chat_uses_groq_and_persists_conversation(self):
        from types import SimpleNamespace

        message = SimpleNamespace(content="The daily target is three.", tool_calls=None)
        response = SimpleNamespace(
            choices=[SimpleNamespace(message=message)]
        )
        client = Mock()
        client.chat.completions.create.return_value = response
        with (
            patch.object(autonomous_agent, "_read_report", return_value={"settings": {}}),
            patch.object(autonomous_agent, "get_client", return_value=client),
        ):
            result = autonomous_agent.chat("admin-session", "What is my daily target?")

        self.assertEqual(result["reply"], "The daily target is three.")
        self.assertEqual(
            [item["role"] for item in post_store.get_agent_messages("admin-session")],
            ["user", "assistant"],
        )

    def test_database_prevents_duplicate_slots_and_topics(self):
        slot = "2026-11-12T08:00"
        self.assertTrue(post_store.claim_run(slot, "2026-11-12T08:00:00+01:00"))
        self.assertFalse(post_store.claim_run(slot, "2026-11-12T08:00:00+01:00"))
        self.assertTrue(post_store.reserve_topic("arsenal transfer", "Arsenal transfer", slot))
        self.assertFalse(post_store.reserve_topic("arsenal transfer", "Arsenal transfer", slot))
        post_store.finish_published_run(
            slot, "arsenal transfer", "Arsenal transfer", "Arsenal Update", "https://blog.test/1"
        )
        snapshot = post_store.dashboard_snapshot("2026-11-12", [slot])
        self.assertEqual(snapshot["published_today"], 1)
        self.assertEqual(snapshot["published_total"], 1)

    def test_source_links_are_embedded_and_escaped(self):
        article = "<p>Context first.</p><p>More reporting.</p>"
        sources = [
            {
                "title": "<Independent report>",
                "link": "https://news.example/story?a=1&b=2",
            }
        ]
        result = blog_writer.ensure_inline_external_links(article, sources)
        self.assertIn("</p><p><strong>Related reporting:</strong>", result)
        self.assertIn("&lt;Independent report&gt;", result)
        self.assertIn("a=1&amp;b=2", result)

    def test_trending_topics_filter_out_non_sports(self):
        self.assertTrue(
            topic_fetcher.is_sports_topic(
                "Nigeria national football team vs Tanzania standings"
            )
        )
        self.assertTrue(topic_fetcher.is_sports_topic("Coco Gauff WTA Finals"))
        self.assertFalse(topic_fetcher.is_sports_topic("Student portal login"))
        self.assertFalse(topic_fetcher.is_sports_topic("Nollywood movie release"))

    def test_news_sources_must_be_recent_and_sports_category(self):
        from datetime import datetime, timedelta, timezone

        recent = datetime.now(timezone.utc).isoformat()
        old = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "results": [
                {
                    "title": "Current sports topic report",
                    "link": "https://news.example/current",
                    "category": ["sports"],
                    "pubDate": recent,
                    "description": "Current report",
                },
                {
                    "title": "Old sports story",
                    "link": "https://news.example/old",
                    "category": ["sports"],
                    "pubDate": old,
                },
                {
                    "title": "Fresh entertainment story",
                    "link": "https://news.example/entertainment",
                    "category": ["entertainment"],
                    "pubDate": recent,
                },
            ]
        }
        with patch.object(redirection_links.requests, "get", return_value=response):
            sources = redirection_links.get_external_news(
                "test-api-key", "sports topic"
            )
        self.assertEqual(
            [source["title"] for source in sources],
            ["Current sports topic report"],
        )
        self.assertTrue(
            redirection_links._source_matches_topic(
                "Super Eagles", "Super Eagles secure a late victory"
            )
        )
        self.assertFalse(
            redirection_links._source_matches_topic(
                "Super Eagles", "Rams sign a tight end after NFL practice"
            )
        )

    def test_pipeline_publishes_new_topics_only(self):
        topics = [
            {"topic": "Arsenal transfer update", "main_idea": "First context"},
            {"topic": "Chelsea transfer update", "main_idea": "Second context"},
        ]
        external_links = [
            {"title": "External report", "link": "https://news.example/report"}
        ]
        service = Mock()
        service.posts.return_value.insert.return_value.execute.return_value = {
            "url": "https://blog.test/post"
        }
        service.posts.return_value.list.return_value.execute.return_value = {
            "items": []
        }

        with (
            patch.object(main, "get_top_trending_topics_with_main_idea", return_value=topics),
            patch.object(main, "get_service", return_value=service),
            patch.object(
                main,
                "get_all_redirection_links",
                return_value={"internal": [], "external": external_links},
            ),
            patch.object(
                main,
                "generate_full_content",
                side_effect=[
                    ("<p>" + "First article paragraph. " * 8 + "</p>", "Title: First"),
                    ("<p>" + "Second article paragraph. " * 8 + "</p>", "Title: Second"),
                ],
            ),
            patch.object(main, "get_blog_ready_image", return_value=None),
        ):
            main.run_blog_pipeline("2026-11-12T08:00", "2026-11-12T08:00:00+01:00")
            main.run_blog_pipeline("2026-11-12T14:00", "2026-11-12T14:00:00+01:00")

        self.assertEqual(service.posts.return_value.insert.call_count, 2)
        bodies = [
            call.kwargs["body"]["content"]
            for call in service.posts.return_value.insert.call_args_list
        ]
        self.assertTrue(all("https://news.example/report" in body for body in bodies))
        self.assertEqual(
            [run["topic"] for run in post_store.dashboard_snapshot(
                "2026-11-12",
                ["2026-11-12T08:00", "2026-11-12T14:00"],
            )["runs"]],
            ["Chelsea transfer update", "Arsenal transfer update"],
        )

    def test_pipeline_skips_sports_topic_already_live_on_blogger(self):
        service = Mock()
        service.posts.return_value.list.return_value.execute.return_value = {
            "items": [{"title": "Coco Gauff eliminated at WTA Finals"}]
        }
        service.posts.return_value.insert.return_value.execute.return_value = {
            "url": "https://blog.test/fresh-sports-topic"
        }
        links = {
            "internal": [],
            "external": [
                {"title": "Current sports story", "link": "https://news.example/a"}
            ],
        }
        with (
            patch.object(
                main,
                "get_top_trending_topics_with_main_idea",
                return_value=[
                    {"topic": "coco gauff", "main_idea": "Tennis"},
                    {"topic": "Fresh football transfer", "main_idea": "Football"},
                ],
            ),
            patch.object(main, "get_service", return_value=service),
            patch.object(main, "get_all_redirection_links", return_value=links),
            patch.object(
                main,
                "generate_full_content",
                return_value=(
                    "<p>" + "A sourced sports update. " * 8 + "</p>",
                    "Title: Fresh football transfer",
                ),
            ),
            patch.object(main, "get_blog_ready_image", return_value=None),
        ):
            main.run_blog_pipeline(
                "2026-11-12T20:00", "2026-11-12T20:00:00+01:00"
            )

        service.posts.return_value.insert.assert_called_once()
        self.assertIn(
            "Fresh football transfer",
            service.posts.return_value.insert.call_args.kwargs["body"]["title"],
        )

    def test_admin_dashboard_requires_login(self):
        flask_app = app.create_app()
        client = flask_app.test_client()
        login_page = client.get("/login")
        token = re.search(
            rb'name="csrf_token" value="([^"]+)"', login_page.data
        ).group(1).decode()

        unauthorized = client.get("/api/status")
        self.assertEqual(unauthorized.status_code, 401)
        login_response = client.post(
            "/login",
            data={"csrf_token": token, "password": flask_app.config["ADMIN_PASSWORD"]},
        )
        self.assertEqual(login_response.status_code, 302)
        status_response = client.get("/api/status")
        self.assertEqual(status_response.status_code, 200)
        self.assertEqual(status_response.get_json()["daily_target"], 3)
        self.assertIn("agent_report", status_response.get_json())
        dashboard = client.get("/")
        csrf = re.search(
            rb'name="agent-csrf-token" content="([^"]+)"', dashboard.data
        ).group(1).decode()
        with patch("autonomous_agent.chat", return_value={"reply": "Ready.", "actions": []}) as agent_chat:
            response = client.post(
                "/api/agent/chat",
                json={"message": "Give me a sports report."},
                headers={"X-CSRF-Token": csrf},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["reply"], "Ready.")
        agent_chat.assert_called_once()


if __name__ == "__main__":
    unittest.main()
