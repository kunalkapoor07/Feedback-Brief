import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from openai import APIConnectionError
import httpx

from app import app, validated_claims


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.env = patch.dict(os.environ, {"ENABLE_MODEL": "0", "VERCEL": ""})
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


if __name__ == "__main__":
    unittest.main()
