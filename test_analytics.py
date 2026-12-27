import unittest

from analytics import analyze_dataset, classify_sentiment
from feedback import ROW_LIMIT, TICKETS, Ticket, inspect_csv, load_csv, parse_csv, parse_mapping_instruction, stats


class AnalyticsTests(unittest.TestCase):
    def test_sentiment_examples(self):
        cases = {
            "Excellent interface, helpful support and very easy to use.": "positive",
            "Payment failed and the checkout is broken.": "negative",
            "I use the application once a week.": "neutral",
            "Great design, but the app crashes.": "mixed",
            "The interface is not easy to use.": "negative",
            "The response was not slow.": "positive",
            "I had no problems.": "positive",
            "The receipt never arrived.": "negative",
            "CSV exports work for me.": "positive",
            "I could not tell who owned this task.": "negative",
        }
        for feedback, sentiment in cases.items():
            with self.subTest(feedback=feedback):
                self.assertEqual(classify_sentiment(feedback), sentiment)

    def test_all_rows_are_covered_and_scope_isolated(self):
        result = analyze_dataset(TICKETS)
        self.assertEqual(result["total"], len(TICKETS))
        self.assertEqual(result["coverage"]["analyzed"], len(TICKETS))
        self.assertEqual(sum(result["sentiment"].values()), len(TICKETS))
        self.assertEqual(sum(theme["count"] for theme in result["themes"]), len(TICKETS))
        self.assertEqual(sum(topic["count"] for topic in result["per_topic"]), len(TICKETS))
        self.assertEqual({row["id"] for row in result["records"]}, {ticket.id for ticket in TICKETS})
        self.assertTrue(all("user" not in row for row in result["records"]))
        scoped = analyze_dataset(TICKETS, "reporting")
        self.assertEqual(scoped["total"], 5)
        self.assertEqual(scoped["users"], 4)
        self.assertTrue(all(row["topic"] == "reporting" for row in scoped["records"]))
        self.assertEqual(analyze_dataset(TICKETS, "unknown")["total"], 0)

    def test_dynamic_clustering_and_priorities(self):
        tickets = (
            Ticket("A", "u1", "hardware", "", "The keyboard backlight is broken."),
            Ticket("B", "u2", "hardware", "", "Keyboard backlight is missing."),
            Ticket("C", "u3", "hardware", "", "Excellent camera autofocus."),
            Ticket("D", "u4", "hardware", "", "Camera autofocus works perfectly."),
        )
        result = analyze_dataset(tickets)
        self.assertEqual(len(result["themes"]), 2)
        highest = result["priorities"][0]
        self.assertGreater(highest["priority_score"], result["priorities"][1]["priority_score"])
        self.assertEqual(set(highest["citations"]), {"A", "B"})
        self.assertTrue(all(row["priority_score"] == 0 for row in result["records"] if row["sentiment"] == "positive"))
        self.assertEqual(result, analyze_dataset(tickets))

    def test_full_300_record_csv(self):
        content = "user_id,topic,feedback\n" + "\n".join(
            f"u{i},topic{i % 5},The dashboard is slow and keeps timing out" for i in range(300))
        result = analyze_dataset(parse_csv(content))
        self.assertEqual(result["coverage"]["analyzed"], 300)
        self.assertEqual(len(result["records"]), 300)
        self.assertEqual(result["sentiment"]["negative"], 300)
        self.assertEqual(sum(theme["count"] for theme in result["themes"]), 300)
        self.assertEqual(result["priorities"][0]["priority"], "high")

    def test_aliases_extra_columns_and_headers(self):
        csv = "Customer ID,Category,Comments,Rating,Department\nx,Billing,Payments failed,1,Operations"
        info = inspect_csv(csv)
        self.assertEqual(info["suggested_mapping"], {"feedback": "Comments", "topic": "Category", "user_id": "Customer ID", "team": "Department", "rating": "Rating"})
        self.assertEqual(info["missing_required"], [])
        self.assertEqual(info["warnings"], [])
        ticket = parse_csv(csv)[0]
        self.assertEqual((ticket.user, ticket.topic, ticket.text, ticket.team),
                         ("x", "billing", "Payments failed", "Operations"))

    def test_manual_map_missing_metadata(self):
        csv = "Freeform,Rating\nPayment failed,1\nHelpful support,5"
        mapping = {"feedback": "Freeform"}
        info = inspect_csv(csv, mapping)
        self.assertTrue(info["generated_users"])
        self.assertTrue(info["generated_topics"])
        tickets = parse_csv(csv, mapping)
        self.assertTrue(all(row.user_generated for row in tickets))
        self.assertEqual(len({row.user for row in tickets}), 2)
        self.assertEqual(tickets[0].topic, "uncategorized")
        self.assertEqual(stats(tickets=tickets)["known_users"], 0)
        result = analyze_dataset(tickets)
        self.assertTrue(result["user_count_is_estimate"])
        self.assertEqual(result["known_users"], 0)

    def test_natural_mapping(self):
        headers = ["Response Text", "Customer Name", "Issue", "Index"]
        result = parse_mapping_instruction(
            "Use Response Text as feedback; map Customer Name to user_id; topic is Issue; feedback_id: Index", headers)
        self.assertEqual(result, {"feedback": "Response Text", "user_id": "Customer Name",
                                  "topic": "Issue", "feedback_id": "Index"})
        with self.assertRaises(ValueError):
            parse_mapping_instruction("Use Random as feedback", headers)
        with self.assertRaises(ValueError):
            parse_mapping_instruction("Use Response Text as feedback and Response Text as team", headers)

    def test_invalid_mapping(self):
        with self.assertRaises(ValueError):
            inspect_csv('"unterminated')
        content = "User,Customer,Category,Comment\nx,y,c,hi"
        self.assertNotIn("user_id", inspect_csv(content)["suggested_mapping"])
        for invalid in ({"feedback": "NoSuchColumn"}, {"feedback": "Comment", "topic": "Comment"},
                        {"unrecognized": "User"}, {"team": "Comment"}):
            with self.subTest(mapping=invalid), self.assertRaises(ValueError):
                parse_csv(content, invalid)

    def test_everyday_files_load_without_manual_mapping(self):
        cases = {
            "pandas index column": (",reviewText,overall\n0,Too slow to use,1\n1,Lovely design,5", 2),
            "semicolons": ("Name;Comment\nA;Late, cold food\nB;Great staff", 2),
            "tabs": ("name\treview\nA\tLate food\nB\tGreat staff", 2),
            "repeated headers": ("Comment,Comment\nx,The parcel arrived late and damaged\ny,The staff were very kind", 2),
            "form question": ("Timestamp,What can we improve?\n2026-01-02,Please answer emails faster\n2026-01-03,Shorter waiting times", 2),
            "blank feedback": ("review\nGood\n\"\"\nBad", 2),
        }
        for name, (content, rows) in cases.items():
            with self.subTest(name):
                self.assertEqual(len(parse_csv(content)), rows)
        self.assertEqual(parse_csv(cases["form question"][0])[0].text, "Please answer emails faster")
        self.assertEqual(parse_csv(cases["repeated headers"][0])[1].text, "The staff were very kind")

    def test_skipped_rows_and_limits_are_reported(self):
        content = "id,review\n1,Good\n1,Bad\n2,\n3,late, and cold\n"
        tickets, notes = load_csv(content)
        self.assertEqual([ticket.id for ticket in tickets], ["CSV-001", "CSV-002"])
        text = " ".join(notes)
        for expected in ("without feedback text", "more values than the header", "numbered instead"):
            self.assertIn(expected, text)
        tickets, notes = load_csv("review\n" + "Slow app\n" * (ROW_LIMIT + 5))
        self.assertEqual(len(tickets), ROW_LIMIT)
        self.assertIn("Only the first", " ".join(notes))

    def test_ratings_settle_vague_text(self):
        self.assertEqual(classify_sentiment("It is what it is.", 0.0), "negative")
        self.assertEqual(classify_sentiment("It is what it is.", 1.0), "positive")
        self.assertEqual(classify_sentiment("The app crashes.", 1.0), "mixed")
        result = analyze_dataset(parse_csv("review,rating\nIt is what it is,1\nFine by me,5 stars\nHm,4/5"))
        self.assertEqual(result["rating"]["average"], 3.33)
        self.assertEqual(result["sentiment"], {"positive": 2, "negative": 1, "neutral": 0, "mixed": 0})

    def test_dates_and_trend(self):
        rows = "\n".join(f"{day}/{month}/2026,{text}" for month, text in ((1, "Great"), (2, "Great"), (6, "Terrible"), (7, "Terrible")) for day in (5, 25))
        tickets = parse_csv("date,review\n" + rows)
        self.assertEqual((tickets[0].date, tickets[1].date), ("2026-01-05", "2026-01-25"))
        trend = analyze_dataset(tickets)["trend"]
        self.assertEqual(trend["unit"], "month")
        self.assertEqual([period["negative"] for period in trend["periods"]], [0, 0, 2, 2])
        self.assertEqual(parse_csv("date,review\n1/25/2026,Good\n2/3/2026,Bad")[1].date, "2026-02-03")

    def test_plain_everyday_sentiment(self):
        cases = {
            "The app keeps logging me out": "negative", "Waited two weeks and nobody replied": "negative",
            "The food was cold when it came": "negative", "Login nahi hota": "negative",
            "Would not recommend": "negative", "dont buy it": "negative", "I will not be back": "negative",
            "Delivery was super quick": "positive", "App bahut acha hai": "positive",
            "I could not be happier": "positive", "Kal order kiya tha": "neutral",
        }
        for feedback, sentiment in cases.items():
            with self.subTest(feedback=feedback):
                self.assertEqual(classify_sentiment(feedback), sentiment)


if __name__ == "__main__":
    unittest.main()
