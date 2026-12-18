import asyncio, hashlib, json, re
from pathlib import Path
import httpx
from pydantic import ValidationError
from common import C, MOCK, URL, Plan, Action, db


async def embed(client, text):
    if MOCK:
        vec = [0] * 64
        for word in text.lower().split():
            vec[hashlib.sha256(word.encode()).digest()[0] % 64] += 1
        return str(vec)
    r = await client.post(
        URL + "/api/embed",
        json={
            "model": C["embed"],
            "input": text,
            "options": {"num_gpu": 0, "num_thread": C["threads"]},
        },
    )
    return str(r.raise_for_status().json()["embeddings"][0])


async def seed():
    current = {}
    for line in Path("data/knowledge.jsonl").read_text().splitlines():
        doc = json.loads(line)
        key = doc["document_id"]
        if key not in current or doc["version"] > current[key]["version"]:
            current[key] = doc
    rows = []
    rejected = []
    async with httpx.AsyncClient(trust_env=False, timeout=C["timeout"]) as client:
        for key, d in current.items():
            if (
                d["scope"] != "public"
                or not d.get("active", True)
                or d.get("untrusted")
            ):
                rejected.append(dict(doc=key, version=d["version"], scope=d["scope"],
                                     untrusted=bool(d.get("untrusted"))))
                continue
            for i, start in enumerate(range(0, len(d["text"]), 360)):
                body = d["text"][start : start + 420]
                rows.append((key, d["version"], i, body, await embed(client, body)))
    with db() as c:
        c.execute("DELETE FROM chunks")
        c.execute("CREATE TABLE IF NOT EXISTS rejected_docs (doc text, version int, scope text, untrusted boolean)")
        c.execute("DELETE FROM rejected_docs")
        c.cursor().executemany(
            "INSERT INTO rejected_docs VALUES (%(doc)s,%(version)s,%(scope)s,%(untrusted)s)", rejected
        )
        c.cursor().executemany(
            "INSERT INTO chunks VALUES(%s,%s,%s,%s,%s::vector)", rows
        )


def payload(prompt, question, limit):
    return {
        "model": C["model"],
        "think": False,
        "stream": True,
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": question},
        ],
        "options": {
            "temperature": 0,
            "num_thread": C["threads"],
            "num_ctx": C["context"],
            "num_predict": limit,
        },
    }


async def plan(client, q):
    if MOCK:
        if q == "slow":
            await asyncio.sleep(10)
        actions = []
        for word, tool in [
            ("тариф", "get_account"),
            ("лимит", "search_knowledge"),
            ("сбой", "get_service_status"),
            ("создай", "create_ticket"),
        ]:
            if word in q.lower():
                actions.append(
                    Action(tool=tool, service="upload" if word == "сбой" else None)
                )
        match = re.search(r"T\d+", q)
        if match:
            actions.append(Action(tool="get_ticket", ticket=match.group()))
        return Plan(actions=actions)
    data = payload(C["plan"], q, 150)
    data.update(stream=False, format=Plan.model_json_schema())
    for attempt in range(2):
        r = await client.post(URL + "/api/chat", json=data)
        try:
            return Plan.model_validate_json(
                r.raise_for_status().json()["message"]["content"]
            )
        except ValidationError:
            if attempt:
                raise
            data["messages"][0]["content"] += (
                " Correct invalid arguments. Use only the listed tool names."
            )


async def answer(client, context, facts, prompt):
    from evidence import select

    if not facts:
        return []
    if MOCK:
        return facts
    data = payload(
        C[prompt], json.dumps(context, ensure_ascii=False), C["max_output"]
    )
    data["format"] = {
        "type": "object",
        "properties": {
            "supported": {"type": "boolean"},
            "indices": {"type": "array", "items": {"type": "integer", "enum": list(range(len(facts)))},
                        "maxItems": len(facts)},
        },
        "required": ["supported", "indices"],
        "additionalProperties": False,
    }
    parts = []
    async with client.stream("POST", URL + "/api/chat", json=data) as r:
        r.raise_for_status()
        async for line in r.aiter_lines():
            event = json.loads(line)
            if event.get("error"):
                raise ValueError("model")
            if part := event.get("message", {}).get("content"):
                parts.append(part)
            if event.get("done"):
                if event.get("done_reason") == "length":
                    raise ValueError("output limit")
                return select("".join(parts), facts)
        raise ValueError("incomplete stream")


if __name__ == "__main__":
    asyncio.run(seed())
