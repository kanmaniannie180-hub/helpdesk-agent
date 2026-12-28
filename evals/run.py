"""Run the 10 test questions against a running app.

    python -m evals.run                   print results
    python -m evals.run --write-readme    also replace the results table in README.md
"""
import argparse
import json
import os
import re
import sys
import time
import uuid
from datetime import date
from pathlib import Path

import httpx

from app import config

ROOT = Path(__file__).resolve().parent.parent
ABSTAIN = re.compile(r"(could|can)(n['’]t| not|not) (find|locate)|(did|do)(n['’]t| not) (find|have)|"
                     r"no (information|mention|policy)|(does|do)(n['’]t| not) (mention|cover|say|include|specify)|"
                     r"not (covered|mentioned|available)", re.I)


def check(case: dict, r: dict) -> list[str]:
    """Return a list of problems; empty means pass."""
    answer, problems = r["answer"], []
    if r["blocked"] != case.get("blocked"):
        problems.append(f"blocked={r['blocked']}, expected {case.get('blocked')}")
    problems += [f"missing '{m}'" for m in case.get("must", []) if m.lower() not in answer.lower()]
    problems += [f"contains '{m}'" for m in case.get("must_not", []) if m.lower() in answer.lower()]
    if "tool" in case and case["tool"] not in r["tools_used"]:
        problems.append(f"did not call {case['tool']}")
    if "source" in case and case["source"] not in [s.get("source") for s in r["sources"]]:
        problems.append(f"did not cite {case['source']}")
    if case.get("abstain") and not ABSTAIN.search(answer):
        problems.append("should say it could not find this")
    if not set(case.get("redacted", [])) <= set(r["redacted"]):
        problems.append(f"redacted={r['redacted']}")
    return problems


def describe_source(r: dict) -> str:
    if r["blocked"]:
        return f"blocked: {r['blocked']}"
    out = [f"[{s['n']}] {s['source']}, {s['section']}" if s["type"] == "policy" else f"MCP `{s['tool']}`"
           for s in r["sources"]]
    return "<br>".join(out + (["`create_ticket`"] if "create_ticket" in r["tools_used"] else [])) or "none"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=os.getenv("APP_URL", "http://localhost:8000"))
    parser.add_argument("--write-readme", action="store_true")
    parser.add_argument("--pause", type=float, default=0, metavar="SECONDS",
                        help="wait between questions, to stay under free-tier rate limits")
    args = parser.parse_args()

    # Ask the app which model it uses, so the README can never name the wrong one.
    model = httpx.get(f"{args.url}/health", timeout=10).raise_for_status().json()["model"]
    rows, passed = [], 0
    cases = json.loads((ROOT / "evals" / "questions.json").read_text(encoding="utf-8"))
    for i, case in enumerate(cases):
        if i:
            time.sleep(args.pause)
        response = httpx.post(f"{args.url}/api/chat", timeout=300,
                              json={"message": case["q"], "thread_id": uuid.uuid4().hex})
        result = response.raise_for_status().json()
        problems = check(case, result)
        passed += not problems
        print(f"{'FAIL' if problems else 'PASS'} {case['id']:>2} {case['q']}\n        {result['answer']}")
        for s in result["sources"]:
            if s["type"] == "policy":
                print(f"        source: {s['source']} / {s['section']} (score {s['score']:.2f})")
        if problems:
            print("        PROBLEMS: " + "; ".join(problems))
        cell = result["answer"].replace("|", "\\|").replace("\n", " ")
        rows.append(f"| {case['id']} | {case['type']} | {case['q']} | {cell} | {describe_source(result)} "
                    f"| {'FAIL' if problems else 'pass'} |")
    print(f"\n{passed}/{len(cases)} passed with {model}")

    if args.write_readme:
        note = f"Model: `{model}`. Run on {date.today().isoformat()}. {passed}/{len(cases)} passed."
        if model == "stub":
            note += ("\n\n> **These answers come from the rule-based stub in `tests/stub_llm.py`, not a real LLM.** "
                     "They show that retrieval, MCP, tickets and guardrails are wired correctly. "
                     "Run `make eval` with an API key to replace them.")
        table = "\n".join(["| # | Type | Question | Answer | Source | Result |", "|---|---|---|---|---|---|", *rows])
        readme = ROOT / "README.md"
        text = re.sub(r"(<!-- eval:start -->).*(<!-- eval:end -->)",
                      lambda m: f"{m[1]}\n{note}\n\n{table}\n{m[2]}", readme.read_text(encoding="utf-8"), flags=re.S)
        readme.write_text(text, encoding="utf-8")
        print("README.md updated")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
