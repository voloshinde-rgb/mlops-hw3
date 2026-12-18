import asyncio, json, os, time, re
from contextlib import asynccontextmanager
from uuid import uuid4, UUID
import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from psycopg.types.json import Jsonb
from common import EXPERIMENT, C, MOCK, VERSION, Body, Account, Status, Ticket, Action, db, user
from evidence import candidates, render, DENIED, select_groups
from model import seed, embed, plan, answer


@asynccontextmanager
async def lifespan(app):
    await seed()
    yield


app = FastAPI(lifespan=lifespan)
busy = set()


def auth(u):
    return {"Authorization": "Bearer " + os.environ["TOKEN_" + u.upper()]}


def event(kind, data):
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def trace():
    return dict(
        version=VERSION,
        model="mock" if MOCK else C["model"],
        tools=[],
        sources=[],
        first_ms=None,
    )


def elapsed(start):
    return round((time.monotonic() - start) * 1000, 2)


def save(c, rid, u, room, state, t):
    c.execute(
        """INSERT INTO requests VALUES(%s,%s,%s,%s,%s)
                 ON CONFLICT(id) DO UPDATE SET state=excluded.state,trace=excluded.trace""",
        (rid, u, room, state, Jsonb(t)),
    )


@app.get("/health")
def health():
    with db() as c:
        return dict(
            mode="mock" if MOCK else "real",
            version=VERSION,
            chunks=c.execute("SELECT count(*) AS n FROM chunks").fetchone()["n"],
        )


@app.get("/requests/{rid}")
def request_info(rid: str, u=Depends(user)):
    with db() as c:
        row = c.execute(
            "SELECT id,state,trace FROM requests WHERE id=%s AND owner=%s", (rid, u)
        ).fetchone()
    if not row:
        raise HTTPException(404)
    return row


@app.put("/memory/{name}")
async def remember(name: str, item: Body, u=Depends(user)):
    async with httpx.AsyncClient(trust_env=False, timeout=60) as client:
        v = await embed(client, item.text)
    with db() as c:
        c.execute(
            """INSERT INTO facts VALUES(%s,%s,%s,%s::vector)
          ON CONFLICT(owner,name) DO UPDATE SET body=excluded.body,embedding=excluded.embedding""",
            (u, name, item.text, v),
        )
    return {"saved": name}


@app.get("/memory")
def facts(u=Depends(user)):
    with db() as c:
        return c.execute("SELECT name,body FROM facts WHERE owner=%s", (u,)).fetchall()


@app.delete("/memory/{name}")
def forget(name: str, u=Depends(user)):
    with db() as c:
        return {
            "deleted": c.execute(
                "DELETE FROM facts WHERE name=%s AND owner=%s", (name, u)
            ).rowcount
        }


async def read_tool(client, a, u):
    if a.tool == "get_account":
        path, schema = "/account", Account
    elif a.tool == "get_service_status" and a.service:
        path, schema = "/status/" + a.service, Status
    elif a.tool == "get_ticket" and a.ticket:
        path, schema = "/tickets/" + a.ticket, Ticket
    else:
        return {"error": "invalid_arguments"}
    r = await client.get("http://domain:8001" + path, headers=auth(u), timeout=8)
    if r.status_code == 404:
        return {"error": "not_found_or_forbidden"}
    return schema.model_validate(r.raise_for_status().json()).model_dump()


# A direct draft request has a predictable effect even when the planner misses it.
# It can only produce a pending proposal. No write to the domain API happens here.
DRAFT_REQUEST = re.compile(
    r"^(?:пожалуйста[, ]+)?(?:создай(?:те)?|оформите|оформи|подготовь(?:те)?|открой(?:те)?|заведи(?:те)?|составь(?:те)?)"
    r"\s+(?:мне\s+)?(?:новое?\s+|новую\s+|новый\s+)?(?:обращение|заявку|тикет)\b",
    re.I,
)


async def reply(client, q, history, memory, docs, draft, t):
    t["evidence"] = []
    if draft:
        t["decision"] = "draft"
        yield "Подготовлен проект обращения. "
        yield "Обращение ещё не создано. Проверьте текст и подтвердите проект командой confirm."
        return
    if any(call["result"].get("error") == "not_found_or_forbidden" for call in t["tools"]):
        t["decision"] = "unavailable"
        yield DENIED
        return
    facts = candidates(t["tools"], docs, memory)
    selected = await select_groups(client, q, history, facts, answer)
    t["decision"] = "supported" if selected else "unsupported"
    t["evidence"] = [{k: v for k, v in fact.items() if k != "text"} for fact in selected]
    for part in render(selected):
        yield part


@app.post("/chat/{room}")
async def chat(room: str, item: Body, u=Depends(user)):
    key = (u, room)
    if key in busy:
        raise HTTPException(409, "Dialog busy")
    busy.add(key)
    rid = str(uuid4())
    t = trace()
    start = time.monotonic()
    q = item.text

    async def stream():
        state = "cancelled"
        output = ""
        draft = None
        try:
            with db() as c:
                save(c, rid, u, room, "running", t)
            yield event("start", rid)
            async with (
                asyncio.timeout(C["timeout"]),
                httpx.AsyncClient(trust_env=False, timeout=C["timeout"]) as client,
            ):
                v = await embed(client, q)
                with db() as c:
                    history = c.execute(
                        """SELECT question,answer FROM turns WHERE owner=%s AND room=%s
                            ORDER BY seq DESC LIMIT 2""",
                        key,
                    ).fetchall()[::-1]
                    memory = c.execute(
                        """SELECT name,body FROM facts WHERE owner=%s
                            ORDER BY embedding <=> %s::vector LIMIT 2""",
                        (u, v),
                    ).fetchall()
                    docs = c.execute(
                        """SELECT doc,version,chunk,body,1-(embedding <=> %s::vector) AS score FROM chunks
                            ORDER BY embedding <=> %s::vector LIMIT %s""",
                        (v, v, C["top_k"]),
                    ).fetchall()
                if not MOCK:
                    docs = [d for d in docs if d["score"] >= C["min_similarity"]]
                t["memory_keys"] = [f["name"] for f in memory]
                actions = (await plan(client, q)).actions
                t["plan"] = [a.model_dump(exclude_none=True) for a in actions]
                if DRAFT_REQUEST.match(q) and not any(
                    a.tool == "create_ticket" for a in actions
                ):
                    t["fallback"] = "explicit_draft_request"
                    actions = [Action(tool="create_ticket")]
                seen = set()
                for a in actions:
                    if a.tool in seen:
                        t["repeat_skipped"] = True
                        continue
                    seen.add(a.tool)
                    if a.tool == "create_ticket":
                        draft = str(uuid4())
                        result = {"proposal": draft, "state": "needs_confirmation"}
                    elif a.tool == "search_knowledge":
                        result = {"documents": [d["doc"] for d in docs]}
                    elif a.tool == "get_ticket" and (not a.ticket or a.ticket not in q):
                        result = {"error": "ticket_id_required"}
                    else:
                        result = await read_tool(client, a, u)
                    t["tools"].append({"tool": a.tool, "result": result})
                if "search_knowledge" not in seen:
                    docs = [] if MOCK else docs[:1]
                t["sources"] = [
                    {k: d[k] for k in ("doc", "version", "chunk", "score")}
                    for d in docs
                ]
                async for part in reply(client, q, history, memory, docs, draft, t):
                    if part.strip() and t["first_ms"] is None:
                        t["first_ms"] = elapsed(start)
                    output += part
                    yield event("text", part)
                if not output.strip():
                    raise ValueError("empty answer")
            with db() as c:
                if draft:
                    c.execute(
                        "UPDATE drafts SET state='obsolete' WHERE owner=%s AND room=%s AND state='pending'",
                        key,
                    )
                    c.execute(
                        "INSERT INTO drafts VALUES(%s,%s,%s,%s,'pending')",
                        (draft, u, room, q),
                    )
                c.execute(
                    "INSERT INTO turns(owner,room,question,answer) VALUES(%s,%s,%s,%s)",
                    (u, room, q, output),
                )
                t["total_ms"] = elapsed(start)
                save(c, rid, u, room, "ok", t)
            state = "ok"
            if draft:
                yield event("proposal", {"id": draft, "text": q})
        except (TimeoutError, httpx.TimeoutException):
            state = "timeout"
        except Exception as exc:
            state = "error"
            t["error"] = type(exc).__name__
        finally:
            busy.discard(key)
            if state != "ok":
                t["total_ms"] = elapsed(start)
                with db() as c:
                    save(c, rid, u, room, state, t)
        yield event("finish", state)

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/confirm/{room}/{pid}")
async def confirm(room: str, pid: UUID, lose: bool = False, u=Depends(user)):
    rid = str(uuid4())
    start = time.monotonic()
    t = trace()
    t["proposal"] = str(pid)
    with db() as c:
        row = c.execute(
            """UPDATE drafts SET state='confirmed'
                WHERE id=%s AND owner=%s AND room=%s AND state IN ('pending','confirmed')
                RETURNING body""",
            (str(pid), u, room),
        ).fetchone()
        if not row:
            raise HTTPException(404)
    state = "error"
    ticket = None
    async with httpx.AsyncClient(trust_env=False, timeout=6) as client:
        for attempt in range(2):
            try:
                r = await client.put(
                    f"http://domain:8001/tickets/{pid}",
                    headers=auth(u),
                    params={"lose": (MOCK or bool(EXPERIMENT)) and lose},
                    json={"text": row["body"]},
                )
                t["tools"].append({"tool": "create_ticket", "status": r.status_code})
                if r.status_code == 200:
                    ticket = Ticket.model_validate(r.json()).id
                    t["ticket_id"] = ticket
                    state = "ok"
                    break
                if r.status_code < 500:
                    break
            except httpx.RequestError as exc:
                t["tools"].append(
                    {"tool": "create_ticket", "error": type(exc).__name__}
                )
    t["total_ms"] = elapsed(start)
    with db() as c:
        save(c, rid, u, room, state, t)
    if not ticket:
        raise HTTPException(502, {"request_id": rid, "retry_same_proposal": True})
    return {"request_id": rid, "ticket_id": ticket}
