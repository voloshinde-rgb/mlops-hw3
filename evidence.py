"""Only server-owned facts can become answer text."""
import json

UNKNOWN = "В доступных источниках нет данных для ответа на этот вопрос."
DENIED = "Обращение не найдено или у вас нет доступа к нему."
SERVICES = {"upload": "Загрузка файлов", "sync": "Синхронизация", "search": "Поиск"}
STATES = {"operational": "работает штатно", "degraded": "работает с перебоями"}


def candidates(tools, docs, memory):
    facts = []
    for call in tools:
        tool, value = call["tool"], call["result"]
        if "error" in value:
            continue
        if tool == "get_account":
            text = f"Ваш тариф - {value['plan']}."
        elif tool == "get_service_status":
            name = SERVICES.get(value["service"], value["service"])
            state = STATES.get(value["status"], "имеет неизвестный статус")
            text = f"{name} {state}."
        elif tool == "get_ticket":
            state = {"open": "открыто", "closed": "закрыто"}.get(value["state"], "статус неизвестен")
            text = f"Обращение {value['id']} - {state}. Текст обращения: «{value['body']}»."
        else:
            continue
        facts.append({"kind": tool, "text": text})
    for d in docs:
        facts.append({"kind": "справка", "text": d["body"].replace("—", "–"),
                      "source": f"{d['doc']} v{d['version']}", "chunk": d["chunk"]})
    for m in memory:
        facts.append({"kind": "предпочтение", "text": f"Вы указали: «{m['body']}».",
                      "name": m["name"]})
    return facts


def select(raw, facts):
    try:
        choice = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(choice, dict) or set(choice) != {"supported", "indices"}:
        return []
    ids = choice["indices"]
    if choice["supported"] is not True or not isinstance(ids, list):
        return []
    if not all(type(i) is int and 0 <= i < len(facts) for i in ids):
        return []
    return [facts[i] for i in sorted(set(ids))]


async def select_groups(client, question, history, facts, choose):
    """Give each evidence group its own index space and allow either to abstain."""
    selected = []
    for documents in (False, True):
        group = [fact for fact in facts if ("source" in fact) == documents]
        if not group:
            continue
        context = {"история": history, "вопрос": question, "факты": dict(enumerate(group))}
        prompt = "documents" if documents else "answer"
        selected.extend(await choose(client, context, group, prompt))
    return selected


def render(selected):
    if not selected:
        yield UNKNOWN
        return
    for i, fact in enumerate(selected):
        yield ("\n" if i else "") + fact["text"]
    links = dict.fromkeys(f["source"] for f in selected if "source" in f)
    if links:
        yield "\nСправка: " + ", ".join(links)
