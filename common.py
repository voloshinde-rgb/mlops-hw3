import json, os, hashlib
from pathlib import Path
from typing import Annotated, Literal
import psycopg
from psycopg.rows import dict_row
from fastapi import Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

C = json.loads(Path("config.json").read_text())
EXPERIMENT = os.getenv("EXPERIMENT", "")
if EXPERIMENT not in ("", "baseline", "candidate"):
    raise ValueError("Unknown experiment")
if EXPERIMENT == "candidate":
    C["answer"] = C["answer"].replace(
        "Статус описывает только работу указанного сервиса.",
        "Для вопроса о сбое прямым ответом является факт get_service_status о запрошенном сервисе, в том числе когда сервис работает штатно.",
    )
S = json.loads(Path("data/service_state.json").read_text())
MOCK = os.getenv("MODE") == "mock"
URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
VERSION = hashlib.sha256(
    b"".join(
        p.read_bytes()
        for p in sorted(Path(".").glob("*"))
        if p.suffix in (".py", ".sql", ".json")
    )
    + b"".join(p.read_bytes() for p in sorted(Path("data").glob("*")))
    + EXPERIMENT.encode()
).hexdigest()[:16]


def db():
    return psycopg.connect(
        host="db",
        user="postgres",
        password=os.environ["DB_PASSWORD"],
        row_factory=dict_row,
        connect_timeout=4,
    )


def user(authorization: Annotated[str, Header()] = ""):
    for u in S["users"]:
        if authorization == "Bearer " + os.environ["TOKEN_" + u.upper()]:
            return u
    raise HTTPException(401, "Invalid token")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Body(Strict):
    text: str = Field(min_length=1, max_length=900)


class Action(Strict):
    tool: Literal[
        "search_knowledge",
        "get_account",
        "get_service_status",
        "get_ticket",
        "create_ticket",
    ]
    service: Literal["upload", "sync", "search"] | None = None
    ticket: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{1,48}$")


class Plan(Strict):
    actions: list[Action] = Field(max_length=3)


class Ticket(Strict):
    id: str
    body: str
    state: str


class Account(Strict):
    plan: str


class Status(Strict):
    service: str
    status: str
