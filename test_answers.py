import unittest

from fastapi.testclient import TestClient

from ai_workflows import MAX_BATCHES, batch_request_count, select_for_ai
from analytics import analyze_dataset
from answers import answer_question, subject_words, suggested_questions
from app import app
from feedback import parse_csv

CSV = """Name,Date,Rating,Review
A,2026-01-02,1,"App bahut slow hai, login nahi hota"
B,2026-01-03,5,Delivery was super quick
C,2026-02-04,2,The food was cold when it came
D,2026-03-05,1,Waited two weeks and nobody replied
E,2026-03-18,4,Friendly staff and fair prices
F,2026-03-18,2,My delivery came late and the box was damaged
"""


class AnswerTests(unittest.TestCase):
    def setUp(self):
        self.tickets = parse_csv(CSV)
        self.analysis = analyze_dataset(self.tickets)

    def ask(self, question, earlier=None):
        return answer_question(question, list(self.tickets), self.analysis, earlier)

    def test_everyday_questions_get_an_answer(self):
        cases = {
            "What are the main complaints?": "complaints", "What do customers dislike?": "complaints",
            "How many negative reviews are there?": "complaints", "kya dikkat hai?": "complaints",
            "What do customers like?": "praise", "What should we improve first?": "improve",
            "Summarize the feedback": "summary", "What do customers say?": "summary",
            "What is the average rating?": "rating", "Is it getting better or worse over time?": "trend",
            "What are people saying about delivery?": "search",
        }
        for question, intent in cases.items():
            with self.subTest(question):
                answer = self.ask(question)
                self.assertEqual(answer["intent"], intent)
                self.assertTrue(answer["headline"])
                self.assertTrue(answer["sources"])
                shown = {ticket.id for ticket in answer["sources"]}
                self.assertTrue(all(set(point["citations"]) <= shown for point in answer["points"]))

    def test_counts_come_from_the_records(self):
        self.assertIn("4 of 6 records (67%)", self.ask("What are the main complaints?")["headline"])
        self.assertIn("2.50 across 6", self.ask("average rating")["headline"])
        self.assertIn("1 of 2 records about delivery", self.ask("delivery problems")["headline"])

    def test_questions_about_the_file(self):
        headers = ["Name", "Date", "Rating", "Review"]
        cases = {
            "kitne rows h": "There are 6 rows of feedback.", "how many rows are there?": "There are 6 rows of feedback.",
            "total records": "There are 6 rows of feedback.", "kitne log hai": "6 different customers.",
            "columns kya hai": "4 columns: Name, Date, Rating, Review.",
            "date range kya hai": "The dates run from 2026-01-02 to 2026-03-18.",
            "how many topics": "No topic column was found.",
        }
        for question, expected in cases.items():
            with self.subTest(question):
                answer = answer_question(question, list(self.tickets), self.analysis, headers=headers)
                self.assertEqual((answer["intent"], answer["headline"]), ("facts", expected))
        # A subject or a sentiment makes it a question about the feedback again.
        self.assertEqual(self.ask("kitne negative h")["intent"], "complaints")
        self.assertIn("2 records about delivery", self.ask("how many reviews about delivery")["headline"])
        self.assertIn("1 of 6 rated records", self.ask("how many 5 star reviews")["headline"])
        self.assertIn("Hello", self.ask("hello")["headline"])

    def test_two_subjects_are_compared(self):
        rows = ["Order Date,Category,Review"] + ["2026-01-02,Delivery,Arrived broken and late"] * 3 + ["2026-02-03,Delivery,Great and fast"]
        rows += ["2026-03-04,Payments,Great and easy"] * 3 + ["2026-03-05,Payments,Terrible and broken"]
        tickets = parse_csv("\n".join(rows))
        analysis = analyze_dataset(tickets)
        for question in ("delivery vs payments", "compare payments and delivery", "delivery versus payment"):
            with self.subTest(question):
                answer = answer_question(question, list(tickets), analysis)
                self.assertEqual(answer["intent"], "segment")
                self.assertIn("“delivery” has more negative or mixed feedback: 75%", answer["headline"])
                self.assertIn("25% for “payments”", answer["headline"])
        self.assertIn("of 4 records about delivery", answer_question("delivery me kya dikkat hai", list(tickets), analysis)["headline"])
        self.assertIn("4 records", answer_question("delivery ke baare me kya bola", list(tickets), analysis)["headline"])
        self.assertIn("1 of 1 record about login", self.ask("login problems")["headline"])
        self.assertEqual(subject_words("logon ko kya pasand hai"), [])
        # Any "... Date" column counts, except dates that are not about the feedback.
        self.assertEqual(tickets[0].date, "2026-01-02")
        self.assertEqual(parse_csv("Birth Date,Review\n1990-01-02,Great and fast")[0].date, "")

    def test_missing_subject_is_stated(self):
        self.assertEqual(self.ask("What causes volcanic eruptions?")["intent"], "no_match")
        self.assertEqual(self.ask("How many people mention payment?")["intent"], "no_match")
        answer = self.ask("problems with blockchain")
        self.assertIn("No feedback mentions “blockchain”", answer["note"])

    def test_follow_up_keeps_the_subject(self):
        answer = self.ask("What should be fixed?", ["What are people saying about delivery?"])
        self.assertEqual([ticket.id for ticket in answer["sources"]], ["CSV-006"])

    def test_every_suggested_question_works(self):
        for question in suggested_questions(self.analysis):
            with self.subTest(question):
                self.assertNotEqual(self.ask(question)["intent"], "no_match")

    def test_endpoint_reports_notes_and_answers(self):
        client = TestClient(app)
        preview = client.post("/api/dataset", json={"csv_text": CSV}).json()
        self.assertEqual(preview["tickets"], 6)
        self.assertIn("higher is better", " ".join(preview["notes"]))
        result = client.post("/api/ask", json={"question": "What are the main complaints?", "csv_text": CSV}).json()
        self.assertEqual(result["mode"], "evidence")
        self.assertIn("67%", result["answer"]["headline"])
        self.assertTrue(result["brief"]["actions"])
        result = client.post("/api/ask", json={"question": "kitne rows h", "csv_text": CSV + "G,2026-03-19,3,\n"}).json()
        self.assertEqual((result["mode"], result["answer"]["headline"]), ("evidence", "There are 6 rows of feedback."))
        self.assertIn("Skipped 1 row(s)", result["answer"]["note"])

    def test_large_datasets_are_sampled_for_claude(self):
        rows = [{"id": str(i), "text": "word " * 100} for i in range(3000)]
        picked = select_for_ai(rows)
        self.assertLessEqual(batch_request_count(picked), MAX_BATCHES)
        self.assertEqual(len({row["id"] for row in picked}), len(picked))
        self.assertEqual(select_for_ai(rows[:20]), rows[:20])


if __name__ == "__main__":
    unittest.main()
