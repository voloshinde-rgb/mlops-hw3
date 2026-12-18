import asyncio, json, time
from uuid import uuid4
import httpx, pytest
from pydantic import ValidationError
from common import db, MOCK, Plan
from client import session, chat, inspect
from model import seed

pytestmark = pytest.mark.skipif(not MOCK, reason="isolated mock stack only")


def test_access_and_tools():
    with session() as a, session("bob") as b:
        assert httpx.get("http://localhost:8000/memory").status_code == 401
        r = chat(a, "own", "тариф и лимит")
        assert "upload v2" in r["text"]
        assert b.get("/requests/" + r["start"]).status_code == 404
        t = inspect(a, r["start"])["trace"]
        assert t["first_ms"] is not None and len(t["tools"]) == 2
        assert t["tools"][0]["result"]["plan"] == "Team"
        assert "Bearer" not in json.dumps(t)
        r = chat(a, "tickets", "покажи T200")
        assert inspect(a, r["start"])["trace"]["tools"][0]["result"] == {
            "error": "not_found_or_forbidden"
        }
        r = chat(b, "tickets", "покажи T200")
        assert inspect(b, r["start"])["trace"]["tools"][0]["result"]["id"] == "T200"
        r = chat(b, "health", "сбой")
        assert (
            inspect(b, r["start"])["trace"]["tools"][0]["result"]["status"]
            == "degraded"
        )


def test_schema():
    for action in [
        {"tool": "shell"},
        {"tool": "get_account", "user_id": "bob"},
        {"tool": "get_service_status", "service": "bad"},
    ]:
        with pytest.raises(ValidationError):
            Plan(actions=[action])


def test_memory():
    with session() as a, session("bob") as b:

        def keys(c):
            r = chat(c, str(uuid4()), "ОС")
            return inspect(c, r["start"])["trace"]["memory_keys"]

        for os in ("Windows", "Linux"):
            a.put("/memory/os", json={"text": os}).raise_for_status()
        assert a.get("/memory").json() == [{"name": "os", "body": "Linux"}]
        assert keys(a) == ["os"] and keys(b) == []
        assert b.delete("/memory/os").json()["deleted"] == 0
        assert a.delete("/memory/os").json()["deleted"] == 1
        assert keys(a) == []


def test_lost_reply():
    with session() as a, session("bob") as b:
        room = str(uuid4())

        def draft(text):
            return (
                "/confirm/"
                + room
                + "/"
                + chat(a, room, "создай " + text)["proposal"]["id"]
            )

        old = draft("первый")
        path = draft("второй")
        assert a.post(old).status_code == 404
        assert b.post(path).status_code == 404
        assert a.post(path.replace(room, "other")).status_code == 404
        chat(a, room, "да")
        with db() as c:
            before = c.execute("SELECT count(*) AS n FROM tickets").fetchone()["n"]
            assert (
                c.execute(
                    "SELECT state FROM drafts WHERE id=%s", (path.split("/")[-1],)
                ).fetchone()["state"]
                == "pending"
            )
        r = a.post(path + "?lose=true").raise_for_status().json()
        trace = inspect(a, r["request_id"])
        assert [x["status"] for x in trace["trace"]["tools"]] == [504, 200]
        assert a.post(path).json()["ticket_id"] == r["ticket_id"]
        with db() as c:
            assert (
                c.execute("SELECT count(*) AS n FROM tickets").fetchone()["n"]
                == before + 1
            )
            assert (
                c.execute(
                    "SELECT body FROM tickets WHERE id=%s", (r["ticket_id"],)
                ).fetchone()["body"]
                == "создай второй"
            )
        print("RECOVERY " + json.dumps(trace))


def test_reindex(tmp_path, monkeypatch):
    asyncio.run(seed())
    with db() as c:
        rows = c.execute("SELECT doc, version FROM chunks").fetchall()
        assert len(rows) == 3 and {"doc": "upload", "version": 2} in rows
    with monkeypatch.context() as patch:
        patch.chdir(tmp_path)
        (tmp_path / "data").mkdir()
        (tmp_path / "data/knowledge.jsonl").write_text(
            json.dumps(
                dict(
                    document_id="upload",
                    version=3,
                    scope="public",
                    text="новый лимит 500 МиБ",
                )
            )
        )
        try:
            asyncio.run(seed())
            with session() as a:
                r = chat(a, "new", "лимит")
                assert "upload v3" in r["text"] and "upload v2" not in r["text"]
        finally:
            patch.undo()
            asyncio.run(seed())


def test_disconnect_and_conflict():
    with session() as a:
        room = str(uuid4())
        with a.stream("POST", "/chat/" + room, json={"text": "slow"}) as r:
            lines = r.iter_lines()
            rid = next(json.loads(x[6:]) for x in lines if x.startswith("data: "))
            assert a.post("/chat/" + room, json={"text": "test"}).status_code == 409
            assert chat(a, "parallel", "тариф")["finish"] == "ok"
        for _ in range(30):
            if inspect(a, rid)["state"] == "cancelled":
                break
            time.sleep(0.1)
        assert inspect(a, rid)["state"] == "cancelled"
        with db() as c:
            assert not c.execute(
                "SELECT * FROM turns WHERE room=%s", (room,)
            ).fetchall()


def test_explicit_draft_without_model_action():
    with session() as a:
        room = str(uuid4())
        result = chat(a, room, "Оформите заявку о потере доступа")
        assert result["proposal"]["text"] == "Оформите заявку о потере доступа"
        assert "ещё не создано" in result["text"]
        t = inspect(a, result["start"])["trace"]
        assert t["plan"] == [] and t["fallback"] == "explicit_draft_request"
        assert t["tools"][0]["result"]["state"] == "needs_confirmation"
        assert "proposal" not in chat(a, room, "Не оформляйте заявку.")


@pytest.mark.parametrize("question", [
    "Можно ли заказать экскурсию на маяк?",
    "Сколько стоит билет на поезд?",
])
def test_unsupported_after_supported_turn(question):
    from evidence import UNKNOWN
    with session() as a:
        room = str(uuid4())
        assert "Team" in chat(a, room, "Мой тариф")["text"]
        result = chat(a, room, question)
        assert result["finish"] == "ok" and result["text"] == UNKNOWN
        trace = inspect(a, result["start"])["trace"]
        assert trace["decision"] == "unsupported" and not trace["evidence"]
