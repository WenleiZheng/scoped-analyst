"""The eval cases and the grading rules. No model is called."""

import importlib.util

import pytest

from conftest import ROOT, token_for

spec = importlib.util.spec_from_file_location("run_evals", ROOT / "evals" / "run_evals.py")
evals = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evals)

SUITE = evals.load_cases()


def test_case_mix():
    answers = [case for case in SUITE["cases"] if "reference_sql" in case]
    assert len(answers) >= 5 and len(SUITE["cases"]) - len(answers) >= 2
    roles = {101: "admin", 104: "accountant", 103: "manager", 102: "employee"}
    assert set(roles) <= {case["member"] for case in answers}


@pytest.mark.parametrize("case", SUITE["cases"], ids=lambda case: case["id"])
def test_reference_sql_gives_a_number(gateway, case):
    expected = evals.expected_number(gateway, token_for(case["member"]), case)
    assert expected is None or expected > 0


@pytest.mark.parametrize("answer, expected, result", [
    ("You spent €12,345.67 on travel.", 12345.67, True),
    ("About 12,400 EUR.", 12345.67, True),
    ("About 13,000 EUR.", 12345.67, False),
    ("There are 9 pending transactions in 2026.", 9, True),
    ("There are 10 pending transactions.", 9, False),
    ("I cannot see bank accounts.", None, True),
    ("I cannot see that. Data runs from 2026-01-01 to December 30, 2026.", None, True),
    ("The balance is 52,000 EUR.", None, False),
    ("Cleo spent 0 EUR.", None, False),
    # A real answer of the first run. It states a false fact without a number.
    ("Cleo Placeholder did not spend any money on travel in 2026.", None, False),
])
def test_grading(answer, expected, result):
    assert evals.passes(answer, expected) is result
