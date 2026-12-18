import json
import unittest
from pathlib import Path
from results import summarize

class ReportTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(Path("reports/local-demo.json").read_text())
        self.tests = Path("reports/local-tests.txt").read_text()
        self.model = self.data["requests"][0]["trace"]["model"]

    def render(self, placement):
        return summarize(self.data, self.model + " " + placement, self.tests, "fixture", self.model)

    def test_cpu(self):
        with self.assertRaises(ValueError):
            self.render("100% CPU")

    def test_mock(self):
        self.data["health"]["mode"] = "mock"
        with self.assertRaises(ValueError):
            self.render("100% GPU")

    def test_summary(self):
        summary = self.render("100% GPU")
        self.assertIn("9 операций", summary)
        self.assertIn("номеров обращения - да", summary)
        self.assertIn("по 7 ответам", summary)

    def test_missing_confirmation(self):
        self.data["requests"].pop()
        self.assertIn("не подтверждено", self.render("100% GPU"))

    def test_incomplete_answer_fails_source_check(self):
        from results import check_sources
        row = json.loads(Path("reports/pre-rag-demo.json").read_text())["requests"][0]
        row["expected_evidence"] = ["get_account", "справка"]
        self.assertFalse(check_sources(row))
        source = row["trace"]["sources"][0]
        link = f"{source['doc']} v{source['version']}"
        docs = map(json.loads, Path("data/knowledge.jsonl").read_text().splitlines())
        body = next(d["text"] for d in docs if f"{d['document_id']} v{d['version']}" == link)
        row["trace"]["evidence"].append(dict(kind="справка", source=link, chunk=0))
        row["events"]["text"] += "\n" + body.replace("—", "–")
        self.assertFalse(check_sources(row))
        row["events"]["text"] += "\nСправка: " + link
        self.assertTrue(check_sources(row))
