import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from openai import APIConnectionError
import httpx

from app import app, validated_claims


class FeedbackTests(unittest.TestCase):
    upload = 'user_id,topic,feedback\nu1,renewal,"Renewal reminder, please"\nu1,renewal,"Renewal link is missing"\nu2,export,Export download'
    def setUp(self):
        self.client = TestClient(app)
        self.env = patch.dict(os.environ, {
            "ENABLE_MODEL": "0", "VERCEL": "", "ANTHROPIC_API_KEY": "", "CLAUDE_DEMO_ACCESS_CODE": "",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def ask(self, question, topic="all"):
        response = self.client.post("/api/ask", json={"question": question, "topic": topic})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_topic_counts_distinguish_users_from_tickets(self):
        result = self.client.get("/api/overview?topic=reporting").json()
        self.assertEqual((result["tickets"], result["users"]), (5, 4))
        self.assertEqual(self.client.get("/api/overview").json()["tickets"], 20)

    def test_known_questions_retrieve_expected_evidence(self):
        cases = [
            ("Why couldn't I connect a bank account during setup?", "onboarding", "FB-001"),
            ("Which CSV export omits a customer reference?", "reporting", "FB-006"),
            ("What happened when the invoice stayed pending after a card payment?", "billing", "FB-013"),
        ]
        for question, topic, expected in cases:
            with self.subTest(question=question):
                result = self.ask(question, topic)
                self.assertEqual(result["mode"], "evidence")
                self.assertIn(expected, [source["id"] for source in result["sources"]])
                self.assertTrue(all(source["topic"] == topic for source in result["sources"]))

    def test_unrelated_question_has_no_match(self):
        self.assertEqual(self.ask("What causes volcanic eruptions?")["mode"], "no_match")

    def test_bad_inputs(self):
        for payload in [{"question": "  "}, {"question": "x" * 301}, {"question": "setup", "topic": "other"}]:
            self.assertEqual(self.client.post("/api/ask", json=payload).status_code, 422)

    def test_unknown_citations_and_invalid_shapes(self):
        for payload in [
            {"claims": [{"text": "Issue", "citations": ["missing"]}]},
            {"claims": [{"text": "Issue", "citations": [{}]}]},
            {"claims": [{"text": "123 affected", "citations": ["FB-001"]}]},
        ]:
            self.assertEqual(validated_claims(payload, [{"id": "FB-001"}]), [])

    def test_optional_model_uses_linked_evidence(self):
        payload = '{"claims":[{"text":"Admin access can block setup.","citations":["FB-001"]}]}'
        with patch.dict(os.environ, {"ENABLE_MODEL": "1", "OPENAI_API_KEY": "fake", "OPENAI_MODEL": "fake"}):
            with patch("app.ChatOpenAI", return_value=RunnableLambda(lambda _: payload)):
                result = self.ask("setup bank account permission", "onboarding")
        self.assertEqual(result["mode"], "model")
        self.assertEqual(result["claims"][0]["citations"], ["FB-001"])

    def test_provider_failure_keeps_evidence(self):
        with patch.dict(os.environ, {"ENABLE_MODEL": "1", "OPENAI_API_KEY": "fake", "OPENAI_MODEL": "fake"}):
            with patch("app.ChatOpenAI", side_effect=APIConnectionError(request=httpx.Request("POST", "https://example.com"))):
                result = self.ask("setup bank account permission", "onboarding")
        self.assertEqual(result["mode"], "model_fallback")
        self.assertTrue(result["sources"])

    def test_home_and_health(self):
        self.assertIn("Customer feedback workspace", self.client.get("/").text)
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})

    def test_vercel_always_uses_key_free_evidence_mode(self):
        with patch.dict(os.environ, {
            "VERCEL": "1", "ENABLE_MODEL": "1", "OPENAI_API_KEY": "fake", "OPENAI_MODEL": "fake",
        }), patch("app.ChatOpenAI") as model:
            result = self.ask("setup bank account permission", "onboarding")
        model.assert_not_called()
        self.assertEqual(result["mode"], "evidence")

    def test_upload_counts_and_retrieval_are_isolated(self):
        preview = self.client.post("/api/dataset", json={"csv_text": self.upload}).json()
        self.assertEqual((preview["tickets"], preview["users"]), (3, 2))
        response = self.client.post("/api/ask", json={
            "question": "renewal reminder", "topic": "renewal", "csv_text": self.upload,
        })
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["stats"]["users"], 1)
        self.assertEqual(data["sources"][0]["text"], "Renewal reminder, please")
        self.assertTrue(all(source["id"].startswith("CSV-") for source in data["sources"]))
        sample = self.ask("renewal reminder")
        self.assertTrue(all(source["id"].startswith("FB-") for source in sample["sources"]))
        self.assertIn("renewal", sample["answer"]["note"])

    def test_upload_accepts_bom_and_multiline_fields(self):
        content = '\ufeffuser_id,topic,feedback\r\nu1,renewal,"first line\r\nsecond line"\r\n'
        result = self.client.post("/api/dataset", json={"csv_text": content})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["tickets"], 1)

    def test_invalid_uploads_return_clear_errors(self):
        cases = [
            ("name,age\na,3", "feedback text"),
            ("user_id,topic,feedback\nu1,renewal", "at least one row"),
            ('user_id,topic,feedback\nu1,renewal,"unterminated', "quoting"),
            ("user_id,topic,feedback\nu1,renewal," + "é" * 1_000_001, "2 MB"),
        ]
        for content, detail in cases:
            with self.subTest(detail=detail):
                response = self.client.post("/api/dataset", json={"csv_text": content})
                self.assertEqual(response.status_code, 422)
                self.assertIn(detail, response.json()["detail"])

    def test_uploaded_text_never_reaches_the_optional_provider(self):
        with patch.dict(os.environ, {
            "ENABLE_MODEL": "1", "OPENAI_API_KEY": "fake", "OPENAI_MODEL": "fake",
        }), patch("app.ChatOpenAI") as model:
            result = self.client.post("/api/ask", json={
                "question": "renewal reminder", "csv_text": self.upload,
            })
        model.assert_not_called()
        self.assertEqual(result.json()["mode"], "evidence")

    def test_free_summary_and_actions_are_tied_to_retrieved_sources(self):
        with patch("app.httpx.post") as provider:
            result = self.ask("Why do CSV exports omit the customer reference?", "reporting")
        provider.assert_not_called()
        allowed = {source["id"] for source in result["sources"]}
        self.assertEqual(result["mode"], "evidence")
        self.assertTrue(result["brief"]["summary"])
        self.assertEqual(result["brief"]["actions"][0]["title"], "Imports and exports")
        self.assertNotIn("Payment and invoices", [item["title"] for item in result["brief"]["actions"]])
        for item in result["brief"]["summary"] + result["brief"]["actions"]:
            self.assertTrue(set(item["citations"]) <= allowed)
        self.assertEqual(self.ask("volcanic eruptions")["brief"], {"summary": [], "actions": []})

    def test_provider_problem_is_explained(self):
        code = "test-code-used-only-in-unit-fixture"
        request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fake", "CLAUDE_DEMO_ACCESS_CODE": code}):
            for status, body, expected in ((401, "secret detail", "rejected the API key"), (429, "", "Try again in a minute"),
                                           (400, "Your credit balance is too low", "no credit")):
                with self.subTest(status=status), patch("app.httpx.post", return_value=httpx.Response(status, text=body, request=request)):
                    result = self.client.post("/api/ask", json={"question": "bank setup", "claude_access_code": code}).json()
                    self.assertEqual(result["mode"], "claude_fallback")
                    self.assertIn(expected, result["message"])
                    self.assertNotIn("secret detail", str(result))
                    self.assertTrue(result["sources"])

    def test_claude_reply_in_a_code_fence_is_read(self):
        code = "test-code-used-only-in-unit-fixture"
        text = ('```json\n{"claims":[{"text":"Admin access can block setup.","citations":["FB-001"]},'
                '{"text":"99 people left.","citations":["FB-001"]}]}\n```')
        response = httpx.Response(200, json={"stop_reason": "end_turn", "content": [{"type": "text", "text": text}]},
                                  request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fake", "CLAUDE_DEMO_ACCESS_CODE": code}), patch("app.httpx.post", return_value=response):
            result = self.client.post("/api/ask", json={"question": "bank setup", "claude_access_code": code}).json()
        self.assertEqual(result["mode"], "claude")
        self.assertEqual([claim["text"] for claim in result["claims"]], ["Admin access can block setup."])

    def test_claude_requires_valid_code_and_csv_consent(self):
        question = {"question": "What blocks bank setup?", "topic": "onboarding"}
        code = "test-code-used-only-in-unit-fixture"
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fake", "CLAUDE_DEMO_ACCESS_CODE": code, "VERCEL": "1"}):
            with patch("app.httpx.post") as provider:
                self.assertTrue(self.client.get("/api/overview").json()["claude_available"])
                self.assertEqual(self.client.post("/api/ask", json=question).json()["mode"], "evidence")
                denied = self.client.post("/api/ask", json={**question, "claude_access_code": "wrong"}).json()
                self.assertEqual(denied["mode"], "claude_denied")
                self.assertTrue(denied["brief"]["summary"])
                blocked = self.client.post("/api/ask", json={
                    "question": "renewal reminder", "csv_text": self.upload, "claude_access_code": code,
                }).json()
                self.assertEqual(blocked["mode"], "claude_consent_required")
            provider.assert_not_called()

    def test_claude_success_and_invalid_citation_fallback(self):
        code = "test-code-used-only-in-unit-fixture"
        question = {"question": "setup bank account permission", "topic": "onboarding", "claude_access_code": code}
        request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        with patch.dict(os.environ, {
            "ANTHROPIC_API_KEY": "fake", "CLAUDE_DEMO_ACCESS_CODE": code, "ANTHROPIC_MODEL": "test-model", "VERCEL": "1",
        }):
            for citation, expected in [("FB-001", "claude"), ("missing", "claude_fallback")]:
                with self.subTest(citation=citation):
                    text = '{"claims":[{"text":"Admin access can block setup.","citations":["' + citation + '"]}]}'
                    response = httpx.Response(200, json={"stop_reason": "end_turn", "content": [
                        {"type": "text", "text": text},
                    ]}, request=request)
                    with patch("app.httpx.post", return_value=response) as provider:
                        result = self.client.post("/api/ask", json=question).json()
                    self.assertEqual(result["mode"], expected)
                    self.assertTrue(result["brief"]["actions"])
                    self.assertEqual(provider.call_args.kwargs["headers"]["x-api-key"], "fake")
                    self.assertEqual(provider.call_args.kwargs["json"]["model"], "test-model")
                    self.assertNotIn(code, str(provider.call_args))
            with patch("app.httpx.post", side_effect=httpx.ReadTimeout("timeout")):
                result = self.client.post("/api/ask", json=question).json()
            self.assertEqual(result["mode"], "claude_fallback")
            self.assertTrue(result["sources"])


    def test_csv_claude_consent_and_cited_recommendations(self):
        code = "test-code-used-only-in-unit-fixture"
        csv = "user_id,topic,team,feedback\nprivate-user,renewal,private-team,Renewal link is missing"
        payload = {"question": "Summarize the feedback", "csv_text": csv, "analysis_type": "overview",
                   "claude_access_code": code, "consent_to_claude": True}
        answer = {"claims": [{"text": "The renewal link is missing.", "citations": ["CSV-001"]}],
                  "actions": [{"title": "Check renewal link", "action": "Reproduce link creation.",
                               "measure": "Link availability", "citations": ["CSV-001"]}]}
        import json
        response = httpx.Response(200, json={"stop_reason": "end_turn",
            "content": [{"type": "text", "text": json.dumps(answer)}]},
            request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fake", "CLAUDE_DEMO_ACCESS_CODE": code}), patch("app.httpx.post", return_value=response) as provider:
            self.assertTrue(self.client.post("/api/dataset", json={"csv_text": csv}).json()["claude_available"])
            result = self.client.post("/api/ask", json=payload).json()
            self.assertEqual(result["mode"], "claude")
            self.assertEqual(result["ai_actions"], [
                {**answer["actions"][0], "owner": "Unassigned", "method": "claude", "distinct_users": 1},
            ])
            sent = str(provider.call_args.kwargs["json"])
            self.assertIn("Renewal link is missing", sent)
            self.assertNotIn("private-user", sent)
            self.assertNotIn("private-team", sent)
            self.assertNotIn(code, sent)
            answer["actions"][0]["citations"] = ["unknown"]
            response = httpx.Response(200, json={"stop_reason": "end_turn",
                "content": [{"type": "text", "text": json.dumps(answer)}]},
                request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
            provider.return_value = response
            result = self.client.post("/api/ask", json=payload).json()
            self.assertEqual(result["mode"], "claude")
            self.assertEqual(result["ai_actions"], [])
            self.assertTrue(result["brief"]["actions"])

    def test_overview_balances_topics_and_preserves_exact_counts(self):
        result = self.client.post("/api/ask", json={"question": "Summarize all feedback", "analysis_type": "overview"}).json()
        self.assertEqual(result["stats"]["tickets"], 20)
        self.assertEqual(len(result["sources"]), 12)
        self.assertEqual(len({row["topic"] for row in result["sources"]}), 4)
        result = self.client.post("/api/ask", json={"question": "Summarize feedback", "analysis_type": "overview",
                                                  "topic": "renewal", "csv_text": self.upload}).json()
        self.assertEqual(result["stats"]["tickets"], 2)
        self.assertEqual(len(result["sources"]), 2)
        self.assertTrue(all(row["topic"] == "renewal" for row in result["sources"]))


if __name__ == "__main__":
    unittest.main()
