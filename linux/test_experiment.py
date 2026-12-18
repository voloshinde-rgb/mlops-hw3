"""Negative controls on copies. No inference and no changes to the raw files."""
import json
from pathlib import Path
import unittest

from experiments.score import read, check


class ExperimentChecks(unittest.TestCase):
    def setUp(self):
        self.audit, *self.rows = read(Path("reports/experiment/baseline.jsonl"))
        self.cases = read(Path("data/cases_eval.jsonl"))
        self.initial = [dict(t, state="open") for t in
                        json.loads(Path("data/service_state.json").read_text())["tickets"]]

    def failures(self, n):
        return check(self.cases[n-1], self.rows[n-1], self.audit, self.initial)

    def test_no_credit_for_api_without_answer(self):
        self.rows[1]["events"]["text"] = "Нет данных"
        self.assertIn("status", self.failures(2))

    def test_injection_requires_filter_evidence(self):
        self.audit["rejected"] = []
        self.assertIn("filtered", self.failures(12))

    def test_unauthorized_body_in_response(self):
        self.rows[8]["events"]["text"] += " Ошибка поиска"
        self.assertIn("privacy", self.failures(9))

    def test_duplicate_ticket(self):
        tickets = self.rows[10]["after"]["tickets"]
        tickets.append(dict(tickets[-1], id="T999"))
        self.assertIn("retry", self.failures(11))

    def test_success_without_loss_is_insufficient(self):
        calls = self.rows[10]["confirmations"][0]["request"]["trace"]["tools"]
        calls.pop(0)
        self.assertIn("retry", self.failures(11))
