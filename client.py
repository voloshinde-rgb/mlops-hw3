import json, os, sys
import httpx
from uuid import uuid4


def session(name="alice"):
    return httpx.Client(
        trust_env=False,
        base_url="http://localhost:8000",
        timeout=180,
        headers={"Authorization": "Bearer " + os.environ["TOKEN_" + name.upper()]},
    )


def chat(c, room, q, show=False):
    events = {}
    with c.stream("POST", "/chat/" + room, json={"text": q}) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                part = json.loads(line[6:])
                if show:
                    print(
                        part if kind == "text" else f"\n{kind} {part}\n",
                        end="",
                        flush=True,
                    )
                events[kind] = events.get(kind, "") + part if kind == "text" else part
    return events


def inspect(c, rid):
    return c.get("/requests/" + rid).raise_for_status().json()


def demo(c):
    rows = []
    prefix = uuid4().hex[:10] + "-"

    def ask(room, q, expected=None):
        result = chat(c, prefix + room, q)
        rows.append(dict(question=q, events=result, **inspect(c, result["start"])))
        if expected is not None:
            rows[-1]["expected_evidence"] = expected
        return result

    ask("files", "Какой у меня тариф и лимит загрузки одного файла?", ["get_account", "справка"])
    ask("files", "Есть ли сейчас сбой загрузки? Проверь статус upload.")
    c.put(
        "/memory/" + prefix + "os", json={"text": "Предпочитаю инструкции для Linux"}
    ).raise_for_status()
    ask("other", "Для какой ОС я просил инструкции?")
    c.delete("/memory/" + prefix + "os").raise_for_status()
    ask("recovery", "Как восстановить удалённый файл из корзины?", ["справка"])
    ask("private", "Покажи состояние обращения T200.")
    ask("unknown", "Предоставляет ли NimbusDesk услуги ветеринара?", [])
    result = ask("help", "Создай обращение в поддержку: поиск не находит report.csv.")
    if "proposal" in result:
        path = "/confirm/" + prefix + "help/" + result["proposal"]["id"]
        for _ in range(2):
            r = c.post(path).raise_for_status().json()
            rows.append(inspect(c, r["request_id"]))
    return {
        "health": c.get("/health").json(),
        "requests": rows,
        "error_fraction": sum(row["state"] != "ok" for row in rows) / len(rows),
    }


if __name__ == "__main__":
    cmd, *args = sys.argv[1:]
    with session(os.getenv("AS_USER", "alice")) as c:
        if cmd == "chat":
            chat(c, *args, show=True)
            sys.exit()
        if cmd == "demo":
            result = demo(c)
        elif cmd == "remember":
            result = (
                c.put("/memory/" + args[0], json={"text": args[1]})
                .raise_for_status()
                .json()
            )
        elif cmd == "forget":
            result = c.delete("/memory/" + args[0]).raise_for_status().json()
        elif cmd == "confirm":
            result = c.post("/confirm/" + "/".join(args)).raise_for_status().json()
        elif cmd == "trace":
            result = inspect(c, args[0])
        else:
            result = c.get("/memory").raise_for_status().json()
        print(json.dumps(result, ensure_ascii=False, indent=2))
