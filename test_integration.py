import io
import json
import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import app
from ai_workflows import RateLimitExceeded

CODE = "test-workspace-code-in-fixture-only-123"
CSV = "Customer,Category,Comment\na,billing,Card payment failed\nb,export,CSV works great"


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.env = patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fake", "CLAUDE_DEMO_ACCESS_CODE": CODE,
                                          "ENABLE_MODEL": "0", "VERCEL": "", "FEEDBACK_ACCOUNTS": "{}"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def provider_response(self, claims, labels=None):
        return httpx.Response(200, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"),
                              json={"stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps({
                                  "claims": claims, "actions": [], "record_labels": labels or []
                              })}]})

    def test_mapping_analytics_exports(self):
        inspect = self.client.post("/api/columns", json={"csv_text": CSV}).json()
        self.assertEqual(inspect["suggested_mapping"]["feedback"], "Comment")
        mapping = {"user_id": "Customer", "topic": "Category", "feedback": "Comment"}
        data = {"csv_text": CSV, "column_map": mapping}
        result = self.client.post("/api/analytics", json=data).json()
        self.assertEqual(result["total"], 2)
        self.assertEqual(sum(result["sentiment"].values()), 2)
        xlsx = self.client.post("/api/export/xlsx", json=data)
        self.assertEqual(xlsx.status_code, 200)
        workbook = load_workbook(io.BytesIO(xlsx.content))
        self.assertEqual(workbook.sheetnames, ["Summary", "Themes", "Records"])
        self.assertEqual(workbook["Records"].max_row, 3)
        pdf = self.client.post("/api/export/pdf", json=data)
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        bad = self.client.post("/api/analytics", json={**data, "topic": "missing"})
        self.assertEqual(bad.status_code, 422)

    def test_xlsx_formula_is_neutralized(self):
        result = self.client.post("/api/export/xlsx", json={"csv_text": "user_id,topic,feedback\nx,test,=HYPERLINK(1)"})
        sheet = load_workbook(io.BytesIO(result.content))["Records"]
        self.assertEqual(sheet["G2"].data_type, "s")
        self.assertTrue(sheet["G2"].value.startswith("'="))

    def test_signed_session_and_logout(self):
        denied = self.client.post("/api/auth/session", json={"access_code": "wrong"})
        self.assertEqual(denied.status_code, 401)
        auth = self.client.post("/api/auth/session", json={"access_code": CODE})
        self.assertEqual(auth.status_code, 200)
        self.assertIn("HttpOnly", auth.headers["set-cookie"])
        self.assertEqual(self.client.get("/api/auth/session").json()["username"], "workspace")
        with patch("app.reserve_ai_requests"), patch("app.httpx.post") as provider:
            provider.return_value = self.provider_response([{"text": "Setup needs admin access.", "citations": ["FB-001"]}])
            result = self.client.post("/api/ask", json={"question": "bank setup permissions", "use_claude": True}).json()
            self.assertEqual(result["mode"], "claude")
        self.client.delete("/api/auth/session")
        self.assertFalse(self.client.get("/api/auth/session").json()["authenticated"])
        self.assertEqual(self.client.post("/api/ask", json={"question": "bank setup", "use_claude": True}).json()["mode"], "claude_denied")

    def test_full_analysis_ai_labels_and_quota(self):
        payload = {"csv_text": CSV, "column_map": {"user_id":"Customer", "topic":"Category", "feedback":"Comment"},
                   "question":"Summarize every row", "analysis_type":"full", "claude_access_code":CODE,"consent_to_claude":True}
        with patch("app.reserve_ai_requests") as reserve, patch("app.httpx.post") as provider:
            provider.return_value = self.provider_response([{"text":"Payment failure reported.", "citations":["CSV-001"]}],
                [{"id":"CSV-001","sentiment":"negative"},{"id":"CSV-002","sentiment":"positive"}])
            result = self.client.post("/api/ask",json=payload).json()
            self.assertEqual(result["mode"],"claude_batch")
            self.assertEqual(result["coverage"]["analyzed_records"],2)
            self.assertEqual(result["ai_sentiment"]["classified"],2)
            self.assertEqual(result["ai_sentiment"]["counts"]["positive"],1)
            reserve.assert_called_once_with("account:workspace",1)
            self.assertNotIn("Customer",str(provider.call_args.kwargs["json"]))
        with patch("app.reserve_ai_requests",side_effect=RateLimitExceeded("Quota reached",42)), patch("app.httpx.post") as provider:
            result = self.client.post("/api/ask",json=payload).json()
            self.assertEqual(result["mode"],"claude_rate_limited")
            self.assertEqual(result["retry_after"],42)
            provider.assert_not_called()

    def test_followup_uses_prior_question_not_previous_ai_text(self):
        with patch("app.reserve_ai_requests"), patch("app.httpx.post") as provider:
            provider.return_value = self.provider_response([{"text":"Setup needs admin access.", "citations":["FB-001"]}])
            result = self.client.post("/api/ask",json={"question":"What should be fixed?", "claude_access_code":CODE,
                "history":[{"role":"user","content":"bank setup permission"},{"role":"assistant","content":"invented prior assertion"}]}).json()
            self.assertEqual(result["mode"],"claude")
            sent = str(provider.call_args.kwargs["json"])
            self.assertIn("bank setup permission",sent)
            self.assertNotIn("invented prior assertion",sent)


if __name__ == "__main__":
    unittest.main()
