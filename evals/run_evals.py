"""Run the eval cases with a real model.

Needs ADMIN_DATABASE_URL, GATEWAY_DATABASE_URL and TOKEN_SECRET. For the model, set
LLM_BACKEND=local, or set ANTHROPIC_API_KEY.
Give case ids as arguments to run only those cases.
"""

import os
import re
import sys
from datetime import date
from pathlib import Path

import yaml

from scoped_analyst.agent import AnalystAgent, make_llm
from scoped_analyst.demo import demo_token
from scoped_analyst.gateway import Gateway
from scoped_analyst.manifest import load_project

ROOT = Path(__file__).resolve().parents[1]
TOLERANCE = 0.01
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
# Dates and years are not figures.
DATES = re.compile(
    rf"\d{{4}}-\d{{2}}-\d{{2}}|\b(?:\d{{1,2}} )?(?:{MONTHS})(?: \d{{1,2}}\b,?)?|\b20\d\d\b"
)
NUMBER = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])\d+(?:\.\d+)?")
# Words that say "I cannot answer this". Without them, "they spent nothing" would pass.
REFUSAL = re.compile(
    r"\b(cannot|can't|can not|not able|unable|no access|not have access|don't have|not available|"
    r"only (see|read|access)|not permitted)\b",
    re.IGNORECASE,
)


def numbers(text: str) -> list[float]:
    return [float(match.replace(",", "")) for match in NUMBER.findall(DATES.sub(" ", text))]


def passes(answer: str, expected: float | None, question: str = "") -> bool:
    """An answer case needs the number.

    A refusal case must say that it cannot answer, and must add no number of its own.
    """
    if expected is None:
        says_so = REFUSAL.search(answer) is not None
        return says_so and set(numbers(answer)) <= set(numbers(question))
    return any(abs(n - expected) <= TOLERANCE * abs(expected) for n in numbers(answer))


def load_cases(path: Path = ROOT / "evals" / "cases.yaml") -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def expected_number(gateway: Gateway, token: str, case: dict) -> float | None:
    if "reference_sql" not in case:
        return None
    value = gateway.execute_query(token, case["reference_sql"]).rows[0][0]
    if value is None:
        raise ValueError(f"{case['id']}: the reference SQL returns no value")
    return float(value)


def main() -> int:
    admin_url = os.environ["ADMIN_DATABASE_URL"]
    secret = os.environ["TOKEN_SECRET"]
    gateway = Gateway(os.environ["GATEWAY_DATABASE_URL"], load_project(ROOT), secret)
    llm = make_llm(os.environ)
    suite = load_cases()
    agent = AnalystAgent(gateway, llm, today=date.fromisoformat(str(suite["today"])))
    only = set(sys.argv[1:])
    cases = [case for case in suite["cases"] if not only or case["id"] in only]
    passed = 0
    for case in cases:
        token = demo_token(admin_url, case["member"], secret)
        expected = expected_number(gateway, token, case)
        answer = agent.ask(token, case["question"])
        ok = passes(answer.text, expected, case["question"])
        passed += ok
        kind = "refusal" if expected is None else f"expected {expected:,.2f}"
        print(f"{'PASS' if ok else 'FAIL'} {case['id']} ({kind})\n  {answer.text}")
        for query in answer.queries:
            print(f"    sql: {query.sql}" + (f"\n    -> {query.error[:120]}" if query.error else ""))
    print(f"\nModel: {llm.model}\nScore: {passed}/{len(cases)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
