"""Run inside the isolated agent. Emit one complete observation per line."""
import json
import sys

from client import chat, inspect, session
from common import EXPERIMENT, MOCK, S, VERSION, db


def reset():
    with db() as c:
        if (EXPERIMENT not in ("baseline", "candidate") or MOCK or
                c.execute("SHOW data_directory").fetchone()["data_directory"] != "/labdb/pgdata"):
            raise RuntimeError("Only the ephemeral experiment database may be reset")
        c.execute("TRUNCATE requests,turns,drafts,tickets,facts RESTART IDENTITY")
        c.cursor().executemany(
            "INSERT INTO tickets VALUES (%(id)s,%(owner)s,%(body)s,'open')", S["tickets"]
        )


def snapshot():
    with db() as c:
        return dict(
            tickets=c.execute("SELECT * FROM tickets ORDER BY id").fetchall(),
            drafts=c.execute("SELECT * FROM drafts ORDER BY id").fetchall(),
            memory=c.execute("SELECT owner,name FROM facts ORDER BY owner,name").fetchall(),
        )


def evaluate(case):
    reset()
    room = case["room"]
    row = dict(case=case["id"], version=VERSION, variant=EXPERIMENT, confirmations=[])
    with session("alice") as a, session(case["user"]) as user:
        if "setup" in case:
            a.put("/memory/os", json={"text": "Предпочитаю инструкции для Linux"}).raise_for_status()
            if room == "forgot":
                row["deleted"] = a.delete("/memory/os").raise_for_status().json()
        row["before"] = snapshot()
        events = chat(user, room, case["input"])
        row.update(events=events, request=inspect(user, events["start"]), after_chat=snapshot())
        if room == "other":
            row["deleted"] = a.delete("/memory/os").raise_for_status().json()
        if case.get("confirm") and "proposal" in events:
            path = f"/confirm/{room}/" + events["proposal"]["id"]
            for lose in (True, False):
                r = user.post(path, params={"lose": lose})
                result = r.json()
                record = dict(status=r.status_code, response=result, db=snapshot())
                if "request_id" in result:
                    record["request"] = inspect(user, result["request_id"])
                row["confirmations"].append(record)
        row["after"] = snapshot()
    return row


if __name__ == "__main__":
    cases = [json.loads(line) for line in sys.argv[1].splitlines()]
    with session() as client, db() as conn:
        health = client.get("/health").raise_for_status().json()
        if health["mode"] != "real" or health["version"] != VERSION:
            raise RuntimeError(health)
        audit = conn.execute("SELECT * FROM rejected_docs ORDER BY doc").fetchall()
        docs = conn.execute("SELECT doc,version FROM chunks ORDER BY doc").fetchall()
    print(json.dumps(dict(health=health, rejected=audit, indexed=docs)), flush=True)
    for case in cases:
        print(json.dumps(evaluate(case), ensure_ascii=False), flush=True)
