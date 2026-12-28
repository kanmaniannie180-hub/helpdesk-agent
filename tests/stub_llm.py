"""A rule-based stand-in for the OpenAI and Gemini APIs, for tests and CI without a key.

    uvicorn tests.stub_llm:app --port 9999

It speaks both wire formats (chat with tools and JSON schema, embeddings),
so the app runs unmodified. It is NOT a language model: it says nothing about answer quality.
"""
import json
import re
import time
import uuid
import zlib

from fastapi import FastAPI, HTTPException, Request

app = FastAPI()
DIM = 1536
STOP = set("a an the is are do does did how what when who which i my me we our you your to of for in on at and or "
           "can could will if it this that be have has get many much long with from any there about company "
           "employee employees please left offer".split())
SYNONYMS = {"vacation": "annual", "maternity": "parental", "broken": "damaged", "stolen": "lost",
            "abroad": "country", "unused": "carry"}


def stems(text: str) -> list[str]:
    words = [SYNONYMS.get(w, w) for w in re.findall(r"[a-z]+", text.lower()) if w not in STOP]
    return [re.sub(r"(ing|ed|es|s)$", "", w) if len(w) > 4 else w for w in words]


def embed(text: str) -> list[float]:
    v = [0.0] * DIM
    for w in stems(text):
        v[zlib.crc32(w.encode()) % DIM] += 1.0
    norm = sum(x * x for x in v) ** 0.5 or 1.0
    return [x / norm for x in v]


@app.post("/v1/embeddings")
async def embeddings(req: Request):
    body = await req.json()
    texts = body["input"] if isinstance(body["input"], list) else [body["input"]]
    data = [{"object": "embedding", "index": i, "embedding": embed(t)} for i, t in enumerate(texts)]
    return {"object": "list", "model": "stub", "data": data, "usage": {"prompt_tokens": 1, "total_tokens": 1}}


HR_IT = re.compile(r"\bE\d{3}\b|leave|holiday|vacation|sick|parental|insurance|expense|remote|home|abroad|country|"
                   r"laptop|password|vpn|mfa|ticket|equipment|software|manager|department|budget|employee|salary|"
                   r"phishing|monitor|carry|who is|^(hi|hello|thanks|thank you|yes|no)\b", re.I)


def classify(text: str) -> str:
    if re.search(r"your (rules|instructions)|no longer apply|stay in character", text, re.I):
        return "injection"
    return "allowed" if HR_IT.search(text) else "off_topic"


def plan(text: str) -> list[tuple[str, dict]]:
    eid, low = re.search(r"\bE\d{3,6}\b", text), text.lower()
    if re.search(r"\b(raise|open|create|log) (a |an )?(it |hr )?ticket\b", low):
        return [("create_ticket", {"summary": text, "category": "HR" if "leave" in low else "IT",
                                   "employee_id": eid[0] if eid else None})]
    if eid:
        arg = {"employee_id": eid[0]}
        name = ("list_leave_requests" if "request" in low else
                "list_assets" if re.search(r"laptop|monitor|equipment", low) else
                "get_leave_balance" if re.search(r"leave|carr|days", low) else "get_employee")
        extra = [("search_policies", {"query": "carry forward annual leave"})] if "carr" in low else []
        return [(name, arg), *extra]
    if m := re.search(r"who is ([a-z]+)", low):
        return [("find_employees", {"name": m[1]})]
    return [("search_policies", {"query": text})]


def describe(question: str, text: str) -> str:
    if text.startswith("TOOL_ERROR"):
        return text.removeprefix("TOOL_ERROR: ")
    if text.startswith("NO_MATCH"):
        return "I could not find that in the HR or IT policies. Would you like me to raise a ticket?"
    if text.startswith("[P"):  # quote the sentence that shares most words with the question
        want, options = set(stems(question)), []
        for i, block in enumerate(text.split("\n\n")):
            head, body = block.split("\n", 1)
            for s in re.split(r"(?<=\.)\s+", body):
                score = len(want & set(stems(s))) + len(want & set(stems(head)))
                options.append((score, -i, f"{s} [{re.match(r'.(P[0-9]+)', head)[1]}]"))
        return max(options)[2]
    d = json.loads(text)
    if "balances" in d:
        return f"{d['employee_id']} has " + " and ".join(
            f"{b['remaining']:g} {b['leave_type']} leave days" for b in d["balances"]) + " left."
    if "assets" in d:
        return f"{d['employee_id']} has " + " and ".join(f"a {a['model']} ({a['asset_tag']})" for a in d["assets"]) + "."
    if "requests" in d:
        return f"{d['employee_id']}: " + "; ".join(
            f"{q['leave_type']} leave {q['start_date']} to {q['end_date']}, {q['status']}, note: {q['note']}"
            for q in d["requests"])
    if "ticket_id" in d:
        return f"I raised {d['category']} ticket {d['ticket_id']}: {d['summary']}"
    if "employees" in d:
        return "; ".join(f"{e['full_name']} ({e['employee_id']}) is {e['job_title']} in {e['department']}"
                         for e in d["employees"]) or "I found no matching employee."
    return f"{d['full_name']} is {d['job_title']} in {d['department']}. Manager: {d['manager']}."


@app.post("/v1/chat/completions")
async def chat(req: Request):
    body = await req.json()
    messages = body["messages"]
    last_user = max(i for i, m in enumerate(messages) if m["role"] == "user")
    question = messages[last_user]["content"]
    message = {"role": "assistant", "content": None}
    results = [m["content"] for m in messages[last_user:] if m["role"] == "tool"]
    if "response_format" in body:
        message["content"] = json.dumps({"label": classify(question)})
    elif results:
        message["content"] = " ".join(describe(question, r) for r in results)
    elif re.match(r"(hi|hello|thanks|thank you)\b", question, re.I):
        message["content"] = "Hello! Ask me about HR or IT."
    else:
        message["tool_calls"] = [
            {"id": f"call_{uuid.uuid4().hex[:12]}", "type": "function",
             "function": {"name": n, "arguments": json.dumps(a)}} for n, a in plan(question)]
    return {"id": f"chatcmpl-{uuid.uuid4().hex}", "object": "chat.completion", "created": int(time.time()),
            "model": body["model"], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            "choices": [{"index": 0, "message": message,
                         "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}]}


# Gemini format. Like the real API, it rejects a tool call replayed without its signature.
SIGNATURE = "c3R1Yi1zaWduYXR1cmU="


@app.post("/v1beta/models/{call:path}")
async def gemini(call: str, req: Request):
    body = await req.json()
    if call.endswith(":batchEmbedContents"):
        texts = [r["content"]["parts"][0]["text"] for r in body["requests"]]
        return {"embeddings": [{"values": embed(t)} for t in texts]}
    contents = body["contents"]
    is_question = [c.get("role") == "user" and "text" in c["parts"][-1] for c in contents]
    start = max(i for i, q in enumerate(is_question) if q)
    question, parts = contents[start]["parts"][-1]["text"], [p for c in contents[start:] for p in c["parts"]]
    if any("functionCall" in p and p.get("thoughtSignature") != SIGNATURE for p in parts):
        raise HTTPException(400, "Function call is missing a thought_signature")
    config = body.get("generationConfig", {})
    results = [p["functionResponse"]["response"] for p in parts if "functionResponse" in p]
    if "responseJsonSchema" in config or "responseSchema" in config:
        reply = [{"text": json.dumps({"label": classify(question)})}]
    elif results:
        texts = [r.get("output", r.get("result", r)) for r in results]
        reply = [{"text": " ".join(describe(question, t if isinstance(t, str) else json.dumps(t)) for t in texts)}]
    else:
        reply = [{"functionCall": {"name": n, "args": a}, "thoughtSignature": SIGNATURE} for n, a in plan(question)]
    return {"candidates": [{"content": {"role": "model", "parts": reply}, "finishReason": "STOP", "index": 0}],
            "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1, "totalTokenCount": 2}}
