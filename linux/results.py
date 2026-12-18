import json
import re
from pathlib import Path
from statistics import median

def check_sources(row):
    expected = set(row["expected_evidence"])
    trace = row["trace"]
    text = row["events"].get("text", "")
    evidence = trace.get("evidence", [])
    if not text or row["state"] != "ok" or {f["kind"] for f in evidence} != expected:
        return False
    if not expected:
        return trace.get("decision") == "unsupported"
    if "get_account" in expected:
        plans = [call["result"].get("plan") for call in trace["tools"] if call["tool"] == "get_account"]
        if not any(plan and plan in text.splitlines()[0] for plan in plans):
            return False
    docs = map(json.loads, Path("data/knowledge.jsonl").read_text().splitlines())
    corpus = {f"{d['document_id']} v{d['version']}": d["text"] for d in docs}
    for fact in evidence:
        if fact["kind"] != "справка":
            continue
        link = fact.get("source")
        if link not in corpus or link not in text.splitlines()[-1]:
            return False
        start = fact["chunk"] * 360
        excerpt = corpus[link][start:start + 420].replace("—", "–")
        if not excerpt or excerpt not in text:
            return False
    return True


def summarize(data, ps, tests, device, model):
    rows = data["requests"]
    if data["health"]["mode"] != "real":
        raise ValueError("Нужна реальная модель")
    gpu = next((line for line in ps.splitlines() if line.split()[:1] == [model]), "")
    if not re.search(r"\b[1-9]\d*%\s+GPU\b", gpu):
        raise ValueError("Ollama не подтвердил размещение Qwen на GPU")
    passed = re.search(r"\b(\d+) passed\b", tests)
    if not passed:
        raise ValueError("Нет итога pytest")
    chat = [r["trace"] for r in rows if "question" in r]
    tickets = [r["trace"].get("ticket_id") for r in rows if "question" not in r]
    repeat = len(tickets) == 2 and tickets[0] and tickets[0] == tickets[1]
    errors = sum(r["state"] != "ok" for r in rows)
    times = [t["first_ms"] for t in chat if t.get("first_ms") is not None]
    latency = f"{median(times):.1f} мс" if times else "нет данных"
    answers = "\n".join(
        f"- {r['question']} - {r.get('events', {}).get('text', 'Нет текста').strip().replace(chr(10), ' ')} "
        f"(`{r['trace'].get('decision', 'нет решения')}`)"
        for r in rows if "question" in r
    )
    checks = "\n".join(
        f"- {r['question']} - {'проверка пройдена' if check_sources(r) else 'проверка не пройдена'}"
        for r in rows if "expected_evidence" in r
    )
    return f"""## Локальный запуск

Версия приложения `{data['health']['version']}`. [Тесты](local-tests.txt) завершились успешно. Число пройденных проверок - {passed[1]}.

```
{device.strip()}
{gpu}
```

[Демонстрация](local-demo.json) содержит {len(rows)} операций. Технических ошибок - {errors}.
Медиана до первого текста по {len(times)} ответам - {latency}.
Совпадение двух номеров обращения - {'да' if repeat else 'не подтверждено'}.
Команда ollama ps показывает размещение модели после демонстрации.
Ниже приведены фактические ответы и решения агента. Автоматической оценки качества нет.

{answers}

Проверка состава источников, текста выдержек, ссылок и отказа при отсутствии данных

{checks}
"""

if __name__ == "__main__":
    folder = Path("reports")
    result = summarize(json.loads((folder / "local-demo.json").read_text()),
        *((folder / name).read_text() for name in ("local-ps.txt", "local-tests.txt", "local-device.txt")),
        json.loads(Path("config.json").read_text())["model"])
    report = folder / "REPORT.md"
    old = report.read_text()
    report.write_text(old.split("## Локальный запуск")[0] + result + "\n## Ограничения" + old.split("## Ограничения", 1)[1])
