import json
import unittest
from pathlib import Path

from evidence import candidates, render, select, UNKNOWN


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.rows = json.loads(Path("reports/before-demo.json").read_text())["requests"]

    def test_missing_evidence(self):
        tools = [{"tool": "search_knowledge", "result": {"documents": []}},
                 {"tool": "get_ticket", "result": {"error": "ticket_id_required"}}]
        self.assertEqual(candidates(tools, [], []), [])
        self.assertEqual(list(render([])), [UNKNOWN])

    def test_unrelated_successful_api_calls(self):
        tools = self.rows[4]["trace"]["tools"]
        facts = candidates(tools, [], [])
        self.assertEqual(len(facts), 2)
        for raw in ('{"supported":false,"indices":[0]}', '{"supported":true,"indices":[]}',
                    '{"supported":true,"indices":[-1]}', '{"supported":true,"indices":[0,2]}',
                    '{"supported":true,"indices":[false]}', self.rows[4]["events"]["text"]):
            self.assertEqual(list(render(select(raw, facts))), [UNKNOWN])
        # Even a mistaken positive choice cannot introduce model-generated claims.
        selected = select('{"supported":true,"indices":[0,1]}', facts)
        self.assertEqual("".join(render(selected)), "Ваш тариф - Team.\nЗагрузка файлов работает штатно.")

    def test_memory_without_documents(self):
        facts = candidates([], [], [{"name": "os", "body": "Linux"}])
        selected = select('{"supported":true,"indices":[0]}', facts)
        self.assertIn("Linux", "".join(render(selected)))
        self.assertEqual(list(render(select('{"supported":false,"indices":[]}', facts))), [UNKNOWN])

    def test_only_selected_sources(self):
        docs = [json.loads(line) for line in Path("data/knowledge.jsonl").read_text().splitlines()][1:3]
        facts = candidates(self.rows[0]["trace"]["tools"],
                           [dict(doc=d["document_id"], version=d["version"], chunk=0, body=d["text"]) for d in docs], [])
        output = "".join(render(select('{"supported":true,"indices":[0,1]}', facts)))
        self.assertIn("Team", output)
        self.assertIn("1024 МиБ", output)
        self.assertIn("upload v2", output)
        self.assertNotIn("trash", output)


class GroupSelectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        row = json.loads(Path("reports/pre-rag-demo.json").read_text())["requests"][0]
        self.question = row["question"]
        source = row["trace"]["sources"][0]
        docs = map(json.loads, Path("data/knowledge.jsonl").read_text().splitlines())
        document = next(d for d in docs if (d["document_id"], d["version"]) ==
                        (source["doc"], source["version"]))
        self.facts = candidates(row["trace"]["tools"], [dict(source, body=document["text"])], [])

    async def run_selection(self, facts, accepted):
        from evidence import select_groups

        async def choose(client, context, group, prompt):
            self.assertEqual(context["факты"], dict(enumerate(group)))
            self.assertEqual(context["вопрос"], self.question)
            # Reproduce a selector that takes only the first fact in each call.
            keep = prompt in accepted
            return select(json.dumps({"supported": keep, "indices": [0] if keep else []}), group)

        return "".join(render(await select_groups(None, self.question, [], facts, choose)))

    async def test_two_independent_first_choices(self):
        output = await self.run_selection(self.facts, {"answer", "documents"})
        for fact in self.facts:
            self.assertIn(fact["text"], output)
        self.assertIn(self.facts[1]["source"], output)

    async def test_retrieval_alone_is_insufficient(self):
        output = await self.run_selection(self.facts, {"answer"})
        self.assertEqual(output, self.facts[0]["text"])
        self.assertEqual(await self.run_selection(self.facts, set()), UNKNOWN)

    async def test_document_only(self):
        doc = self.facts[1]
        output = await self.run_selection([doc], {"documents"})
        self.assertIn(doc["text"], output)
        self.assertIn(doc["source"], output)
