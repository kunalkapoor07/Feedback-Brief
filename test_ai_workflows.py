import threading
import unittest

from ai_workflows import (
    BATCH_MAX_ROWS,
    BATCH_WORKERS,
    QuotaLimiter,
    RateLimitExceeded,
    batch_request_count,
    contextual_question,
    grounded_followup,
    run_batch_analysis,
    validate_record_labels,
)


def sample_sources(n=300):
    return [
        {"id": f"ID-{i:03}", "text": f"Feedback for record {i}: " + "product notes " * 20,
         "user": f"private user {i}", "team": "private team"}
        for i in range(n)
    ]


def valid_response(rows):
    refs = [rows[0]["id"]]
    return (
        [{"text": "The feedback needs verification.", "citations": refs}],
        [{"title": "Inspect workflow", "action": "Reproduce the reported issue.",
          "measure": "Completion rate", "citations": refs}],
    )


class BatchTests(unittest.TestCase):
    def test_full_scope_covered_once_with_privacy(self):
        sources = sample_sources()
        seen = []
        lock = threading.Lock()
        call_count = 0
        active = 0
        peak = 0

        def summarize(question, rows, overview):
            nonlocal call_count, active, peak
            self.assertTrue(overview)
            self.assertLessEqual(len(rows), BATCH_MAX_ROWS)
            self.assertTrue(all(set(row) == {"id", "text"} for row in rows))
            with lock:
                active += 1
                peak = max(peak, active)
                call_count += 1
                seen.extend(row["id"] for row in rows)
                active -= 1
            return valid_response(rows)

        result = run_batch_analysis("Summarize feedback", sources, summarize)
        self.assertEqual(result["mode"], "claude_batch")
        self.assertCountEqual(seen, [row["id"] for row in sources])
        self.assertEqual(call_count, batch_request_count(sources))
        self.assertEqual(result["coverage"]["analyzed_records"], 300)
        self.assertEqual(result["coverage"]["failed_records"], 0)
        self.assertTrue(result["coverage"]["complete"])
        self.assertLessEqual(peak, BATCH_WORKERS)
        # Headline deduplication must not remove per-batch evidence.
        self.assertEqual(len(result["claims"]), 1)
        self.assertEqual(len(result["batches"]), call_count)
        self.assertEqual(len(result["sources"]), call_count)

    def test_byte_limit_partitions_long_records_without_drop(self):
        sources = [{"id": f"ID-{i:03}", "text": "न" * 350} for i in range(95)]
        expected = batch_request_count(sources)
        self.assertGreater(expected, 2)
        seen = []

        def summarize(_, rows, __):
            seen.extend(row["id"] for row in rows)
            return valid_response(rows)

        result = run_batch_analysis("What are the concerns?", sources, summarize)
        self.assertTrue(result["coverage"]["complete"])
        self.assertCountEqual(seen, [row["id"] for row in sources])

    def test_partial_failure_coverage_uses_successful_rows_only(self):
        sources = sample_sources(110)

        def summarize(_, rows, __):
            if rows[0]["id"] == "ID-050":
                raise RuntimeError("provider timeout")
            if rows[0]["id"] == "ID-100":
                return [{"text": "Fake", "citations": ["invented"]}], []
            return valid_response(rows)

        result = run_batch_analysis("Summarize", sources, summarize)
        self.assertEqual(result["mode"], "claude_batch_partial")
        self.assertEqual(result["coverage"]["analyzed_records"], 50)
        self.assertEqual(result["coverage"]["failed_records"], 60)
        self.assertEqual(result["coverage"]["successful_batches"], 1)
        self.assertFalse(result["coverage"]["complete"])
        self.assertEqual([row["id"] for row in result["sources"]], ["ID-000"])

    def test_empty_or_malformed_response_falls_back(self):
        result = run_batch_analysis("Summarize", sample_sources(2), lambda *args: ([], []))
        self.assertEqual(result["mode"], "claude_fallback")
        self.assertEqual(result["coverage"]["analyzed_records"], 0)
        self.assertEqual(result["coverage"]["failed_records"], 2)
        self.assertEqual(result["sources"], [])
        result = run_batch_analysis("Summarize", [], lambda *args: self.fail("Unexpected call"))
        self.assertEqual(result["coverage"]["total_batches"], 0)
        self.assertFalse(result["coverage"]["complete"])


class BatchSentimentTests(unittest.TestCase):
    def test_legacy_adapter_keeps_claim_coverage(self):
        result = run_batch_analysis("Summarize", sample_sources(4),
                                    lambda _, rows, __: valid_response(rows))
        self.assertEqual(result["mode"], "claude_batch")
        self.assertTrue(result["coverage"]["complete"])
        self.assertEqual(result["ai_sentiment"]["classified"], 0)
        self.assertEqual(result["ai_sentiment"]["total"], 4)
        self.assertFalse(result["ai_sentiment"]["complete"])

    def test_all_three_hundred_records_receive_valid_labels(self):
        sources = sample_sources(300)
        labels = ("positive", "neutral", "negative", "mixed")

        def summarize(_, rows, __):
            return (*valid_response(rows), [{"id": row["id"],
                     "sentiment": labels[int(row["id"].split("-")[1]) % 4]} for row in rows])

        result = run_batch_analysis("Summarize", sources, summarize)
        sentiment = result["ai_sentiment"]
        self.assertTrue(sentiment["complete"])
        self.assertEqual(sentiment["classified"], 300)
        self.assertEqual(sentiment["total"], 300)
        self.assertEqual(sentiment["counts"], {"positive": 75, "neutral": 75, "negative": 75, "mixed": 75})
        self.assertCountEqual([row["id"] for row in sentiment["records"]], [row["id"] for row in sources])

    def test_unknown_malformed_and_duplicate_labels_do_not_inflate_counts(self):
        sources = sample_sources(4)
        labels = [
            {"id": "ID-000", "sentiment": "positive"},
            {"id": "ID-000", "sentiment": "negative"},
            {"id": "ID-001", "sentiment": "invalid"},
            {"id": "ID-002", "sentiment": "mixed"},
            {"id": "ID-003", "sentiment": "neutral"},
            {"id": "ID-003", "sentiment": "neutral"},
            {"id": "unknown", "sentiment": "positive"},
            {"id": [], "sentiment": "neutral"},
            None,
        ]
        result = run_batch_analysis("Summarize", sources,
                                    lambda _, rows, __: (*valid_response(rows), labels))
        self.assertTrue(result["coverage"]["complete"])
        self.assertFalse(result["ai_sentiment"]["complete"])
        self.assertEqual(result["ai_sentiment"]["classified"], 1)
        self.assertEqual(result["ai_sentiment"]["records"], [{"id":"ID-002","sentiment":"mixed"}])
        self.assertEqual(result["ai_sentiment"]["counts"]["mixed"], 1)

    def test_labels_coverage_independent_from_unavailable_claims(self):
        result = run_batch_analysis("Read sentiment", sample_sources(2),
                                    lambda *args: ([], [], [{"id":"ID-001", "sentiment":"positive"}]))
        self.assertEqual(result["mode"], "claude_fallback")
        self.assertEqual(result["coverage"]["analyzed_records"], 0)
        self.assertEqual(result["ai_sentiment"]["classified"], 1)
        self.assertEqual(result["ai_sentiment"]["counts"]["positive"], 1)

    def test_non_list_labels_are_rejected(self):
        self.assertEqual(validate_record_labels({"id": "ID-000", "sentiment": "mixed"}, {"ID-000"}), [])


class FollowupTests(unittest.TestCase):
    def test_only_prior_user_questions_in_context(self):
        history = [
            {"role": "user", "content": "Tell me about CSV exports"},
            {"role": "assistant", "content": "FAKE_UNVERIFIED_CLAIM"},
        ]
        question = contextual_question("What should be done?", history)
        self.assertIn("What should be done?", question)
        self.assertIn("Tell me about CSV exports", question)
        self.assertNotIn("FAKE_UNVERIFIED_CLAIM", question)

    def test_followup_revalidates_citations(self):
        sources = sample_sources(1)
        history = [{"role": "user", "content": "What was the main issue?"}]

        def summarize(question, rows, overview):
            self.assertFalse(overview)
            self.assertIn("main issue", question)
            self.assertEqual(set(rows[0]), {"id", "text"})
            return [{"text": "This was reported.", "citations": ["other-dataset"]}], []

        self.assertEqual(grounded_followup("What next?", sources, history, summarize), ([], []))

    def test_history_bounded_and_malformed_ignored(self):
        history = [{"role": "user", "content": f"q{i}" + "x" * 600} for i in range(10)]
        history += [None, {"role": "assistant", "content": "fake"}]
        result = contextual_question("Follow up", history)
        self.assertLess(len(result), 1000)
        self.assertIn("q7", result)
        self.assertIn("q9", result)
        self.assertNotIn("q6", result)


class QuotaTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.limiter = QuotaLimiter(per_minute=3, per_day=5, global_minute=6, global_day=10, clock=lambda: self.now)

    def test_minute_and_daily_limits_are_atomic(self):
        self.limiter.reserve("a", 3)
        with self.assertRaises(RateLimitExceeded) as error:
            self.limiter.reserve("a", 1)
        self.assertEqual(error.exception.retry_after, 60)
        self.now += 60
        self.limiter.reserve("a", 2)
        with self.assertRaises(RateLimitExceeded):
            self.limiter.reserve("a", 1)
        self.now += QuotaLimiter.DAY
        self.limiter.reserve("a", 3)

    def test_global_limit_applies_between_clients(self):
        self.limiter.reserve("a", 3)
        self.limiter.reserve("b", 3)
        with self.assertRaises(RateLimitExceeded):
            self.limiter.reserve("c", 1)
        self.now += 60
        self.limiter.reserve("c", 2)

    def test_failed_reservation_does_not_consume_calls(self):
        with self.assertRaises(RateLimitExceeded):
            self.limiter.reserve("private-ip", 4)
        self.limiter.reserve("private-ip", 3)
        self.assertNotIn("private-ip", self.limiter._clients)


if __name__ == "__main__":
    unittest.main()
