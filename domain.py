from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID
from fastapi import FastAPI, Depends, HTTPException, Response
from common import EXPERIMENT, S, MOCK, db, user, Body, Account, Ticket, Status


@asynccontextmanager
async def lifespan(app):
    with db() as c:
        c.execute(Path("schema.sql").read_text())
        for t in S["tickets"]:
            c.execute(
                "INSERT INTO tickets VALUES (%s,%s,%s,'open') ON CONFLICT DO NOTHING",
                (t["id"], t["owner"], t["body"]),
            )
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/account")
def account(u=Depends(user)) -> Account:
    return Account(plan=S["accounts"][S["users"][u]])


@app.get("/status/{service}")
def status(service: str, u=Depends(user)) -> Status:
    services = S["status"][S["users"][u]]
    if service not in services:
        raise HTTPException(422)
    return Status(service=service, status=services[service])


@app.get("/tickets/{key}")
def ticket(key: str, u=Depends(user)) -> Ticket:
    with db() as c:
        row = c.execute(
            "SELECT id,body,state FROM tickets WHERE id=%s AND owner=%s", (key, u)
        ).fetchone()
    if not row:
        raise HTTPException(404)
    return Ticket(**row)


@app.put("/tickets/{proposal}", response_model=Ticket)
def create(proposal: UUID, item: Body, lose: bool = False, u=Depends(user)):
    key = "T" + proposal.hex
    with db() as c:
        new = c.execute(
            "INSERT INTO tickets VALUES(%s,%s,%s,'open') ON CONFLICT DO NOTHING",
            (key, u, item.text),
        ).rowcount
        result = c.execute(
            "SELECT id,body,state FROM tickets WHERE id=%s AND owner=%s", (key, u)
        ).fetchone()
        if not result or result["body"] != item.text:
            raise HTTPException(409)
    # The write is committed before the injected loss of the success response.
    if (MOCK or bool(EXPERIMENT)) and lose and new:
        return Response(status_code=504)
    return result
