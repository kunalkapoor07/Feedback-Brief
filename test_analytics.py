import unittest

from analytics import analyze_dataset, classify_sentiment
from feedback import TICKETS, Ticket, inspect_csv, parse_csv, parse_mapping_instruction, stats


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
        self.assertEqual(info["suggested_mapping"], {"feedback": "Comments", "topic": "Category", "user_id": "Customer ID", "team": "Department"})
        self.assertEqual(info["missing_required"], [])
        self.assertEqual(len(info["warnings"]), 1)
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

    def test_invalid_and_ambiguous_mapping(self):
        for content in ("Customer ID,customer_id,feedback\nx,y,Hello",
                        "user_id,topic,feedback,\nx,y,z,q",
                        '"unterminated'):
            with self.subTest(content=content), self.assertRaises(ValueError):
                inspect_csv(content)
        content = "User,Customer,Category,Comment\nx,y,c,hi"
        self.assertIn("user_id", inspect_csv(content)["missing_required"])
        with self.assertRaises(ValueError):
            parse_csv(content)
        for invalid in ({"feedback": "NoSuchColumn"}, {"feedback": "Comment", "topic": "Comment"},
                        {"unrecognized": "User"}, {"team": "Comment"}):
            with self.subTest(mapping=invalid), self.assertRaises(ValueError):
                parse_csv(content, invalid)


if __name__ == "__main__":
    unittest.main()
