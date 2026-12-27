import unittest

from insights import build_brief, describe_actions, validate_actions


class ActionPlanTests(unittest.TestCase):
    def setUp(self):
        self.sources = [
            {"id": "A", "user": "same", "text": "CSV export lacks a customer reference."},
            {"id": "B", "user": "same", "text": "CSV export lacks a field."},
            {"id": "C", "user": "other", "text": "CSV export dates shift."},
        ]
        self.item = {
            "title": "Check exports", "action": "Compare export against a known fixture.",
            "measure": "Count missing fields.", "owner": "Engineering", "citations": ["A", "B", "C"],
        }

    def test_key_free_plan_counts_people_from_its_citations(self):
        action = build_brief(self.sources)["actions"][0]
        self.assertEqual((action["owner"], action["distinct_users"], action["method"]), ("Engineering", 2, "rules"))

    def test_claude_action_owner_and_evidence(self):
        actions = validate_actions({"actions": [self.item]}, {"A", "B", "C"})
        detail = describe_actions(actions, self.sources, "claude")[0]
        self.assertEqual(detail, {**self.item, "distinct_users": 2, "method": "claude"})
        for change in [{"owner": "None assigned"}, {"owner": {}}, {"owner": None}]:
            actual = validate_actions({"actions": [{**self.item, **change}]}, {"A", "B", "C"})
            self.assertEqual(actual[0]["owner"], "Unassigned")
        self.assertEqual(validate_actions({"actions": [{**self.item, "citations": ["missing"]}]}, {"A"}), [])
