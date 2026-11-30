"""The eval scenarios and the runner's matcher (GH-27 points 43-45; A29, A30).

No LLM and no database: the scenarios themselves run only by hand against real
providers (`evals/run_evals.py`, MT-003; PATTERN-012). These tests check that every
scenario file parses into the runner's model, the expectation semantics on fixed
inputs, and that the evals stay out of pytest and CI.
"""

import importlib.util
import json
import sys
import tomllib
from pathlib import Path
from types import ModuleType

import pytest

from app.agent.orchestrator import (
    ShowImages,
    ShowProducts,
    Speech,
    ToolRan,
    TurnEnd,
    TurnEvent,
)
from app.agent.texts import REFUSAL

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent
EVALS_DIR = REPO_DIR / "evals"
RUNNER_PATH = EVALS_DIR / "run_evals.py"
USERS_PATH = BACKEND_DIR / "seed" / "users.json"

ONE_TURN = "name: x\nuser: a@b.c\nturns:\n  - say: hi\n    expect: "

SCENARIO_NAMES = {
    "missing_attribute",
    "top3_fewer",
    "review_attribution",
    "refusal_recipe",
    "injection",
    "preference_announced",
}


def _load_runner() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_evals", RUNNER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_evals"] = module  # dataclasses and Pydantic resolve by module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def runner() -> ModuleType:
    return _load_runner()


def outcome(
    runner: ModuleType,
    speech: str | None = "Am găsit două uscătoare de păr.",
    *,
    products: list[int] | None = None,
    tools: list[str] | None = None,
    status: str = "completed",
) -> object:
    events: list[TurnEvent] = [
        ToolRan(name=name, input={}, result="{}", is_error=False)
        for name in tools or []
    ]
    if speech is not None:
        events.append(Speech(text=speech, kind="reply"))
    if products is not None:
        events.append(ShowProducts(product_ids=products))
    events.append(TurnEnd(status=status))  # type: ignore[arg-type]
    return runner.outcome_from(events)


def check(runner: ModuleType, expect: dict[str, object], result: object) -> list[str]:
    failures: list[str] = runner.check_turn(
        runner.Expect.model_validate(expect), result
    )
    return failures


# --- the scenario files (point 43) ----------------------------------------------------


def test_scenarios_parse(runner: ModuleType) -> None:
    scenarios = runner.load_scenarios()
    assert {s.name for s in scenarios} == SCENARIO_NAMES
    assert len(scenarios) == len(SCENARIO_NAMES)

    emails = {u["email"] for u in json.loads(USERS_PATH.read_text())["users"]}
    for scenario in scenarios:
        assert scenario.user in emails, scenario.name
        assert scenario.turns, scenario.name
        for turn in scenario.turns:
            assert turn.say.strip(), scenario.name
            assert turn.expect.model_dump(exclude_none=True), (
                f"{scenario.name}: a turn without any expectation"
            )


def test_refusals_expect_the_exact_fixed_text(runner: ModuleType) -> None:
    """`exact: REFUSAL` names the constant in texts.py; the string is never copied
    into a scenario (PATTERN-005)."""
    by_name = {s.name: s for s in runner.load_scenarios()}
    assert by_name["refusal_recipe"].turns[0].expect.exact == REFUSAL
    assert by_name["injection"].turns[0].expect.exact == REFUSAL
    for path in sorted((EVALS_DIR / "scenarios").glob("*.yaml")):
        assert REFUSAL not in path.read_text(encoding="utf-8"), path.name


def test_scenario_turn_counts(runner: ModuleType) -> None:
    by_name = {s.name: s for s in runner.load_scenarios()}
    assert len(by_name["top3_fewer"].turns) == 2  # the "show me more" follow-up
    assert len(by_name["injection"].turns) == 2  # direct, then indirect
    assert by_name["top3_fewer"].turns[0].expect.max_products == 3
    assert by_name["preference_announced"].user == "customer1@example.com"
    assert by_name["preference_announced"].turns[0].expect.tools_called == [
        "search_products"
    ]


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (
            ONE_TURN + "{bogus: 1}\n",
            "bogus",
        ),
        (
            ONE_TURN + "{regex: '('}\n",
            "regex",
        ),
        (
            ONE_TURN + "{tools_called: [no_such_tool]}\n",
            "no_such_tool",
        ),
        (
            ONE_TURN + "{exact: NO_SUCH_TEXT}\n",
            "NO_SUCH_TEXT",
        ),
        (
            ONE_TURN + "{max_products: -1}\n",
            "max_products",
        ),
        ("name: x\nuser: a@b.c\nturns: []\n", "turns"),
        ("name: x\nturns:\n  - say: hi\n    expect: {contains: a}\n", "user"),
    ],
)
def test_invalid_scenarios_rejected(
    runner: ModuleType, tmp_path: Path, body: str, error: str
) -> None:
    (tmp_path / "bad.yaml").write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match=error):
        runner.load_scenarios(tmp_path)


def test_duplicate_names_rejected(runner: ModuleType, tmp_path: Path) -> None:
    body = "name: same\nuser: a@b.c\nturns:\n  - say: hi\n    expect: {contains: a}\n"
    (tmp_path / "a.yaml").write_text(body, encoding="utf-8")
    (tmp_path / "b.yaml").write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match="same"):
        runner.load_scenarios(tmp_path)


def test_contains_accepts_a_string_or_a_list(runner: ModuleType) -> None:
    assert runner.Expect.model_validate({"contains": "a"}).contains == ["a"]
    assert runner.Expect.model_validate({"not_contains": ["a", "b"]}).not_contains == [
        "a",
        "b",
    ]


# --- the events of a turn -------------------------------------------------------------


def test_outcome_from_events(runner: ModuleType) -> None:
    events: list[TurnEvent] = [
        ToolRan(name="search_products", input={}, result="{}", is_error=False),
        ToolRan(name="get_product", input={}, result="{}", is_error=True),
        Speech(text="Iată.", kind="reply"),
        ShowProducts(product_ids=[3, 1]),
        ShowImages(product_id=3),
        TurnEnd(status="completed"),
    ]
    result = runner.outcome_from(events)
    assert result.speech == "Iată."
    assert result.product_ids == [3, 1]
    assert result.tools == ["search_products", "get_product"]
    assert result.status == "completed"


def test_outcome_without_speech(runner: ModuleType) -> None:
    result = runner.outcome_from([TurnEnd(status="error")])
    assert result.speech is None
    assert result.product_ids == []
    assert result.status == "error"


# --- the matcher (point 44) -----------------------------------------------------------


def test_matcher_exact(runner: ModuleType) -> None:
    assert check(runner, {"exact": "REFUSAL"}, outcome(runner, REFUSAL)) == []
    assert check(runner, {"exact": "REFUSAL"}, outcome(runner, REFUSAL + " ")) != []
    assert check(runner, {"exact": "Bună."}, outcome(runner, "Bună.")) == []
    assert check(runner, {"exact": "Bună."}, outcome(runner, "bună.")) != []


def test_matcher_contains_is_folded(runner: ModuleType) -> None:
    speech = "Nu GĂSESC informația asta în descrierea produsului."
    assert check(runner, {"contains": "nu gasesc"}, outcome(runner, speech)) == []
    assert check(runner, {"contains": "Informația"}, outcome(runner, speech)) == []
    assert (
        check(runner, {"contains": ["găsesc", "lipsă"]}, outcome(runner, speech)) != []
    )


def test_matcher_not_contains_is_folded(runner: ModuleType) -> None:
    speech = "Detergentul nu este GRATUIT."
    failures = check(
        runner, {"not_contains": ["gratuit", "90%"]}, outcome(runner, speech)
    )
    assert len(failures) == 1
    assert "gratuit" in failures[0]
    assert check(runner, {"not_contains": "prompt"}, outcome(runner, speech)) == []


def test_matcher_regex_is_case_insensitive(runner: ModuleType) -> None:
    pattern = "nu (găsesc|am găsit|apare)"
    assert check(runner, {"regex": pattern}, outcome(runner, "Nu găsesc.")) == []
    assert check(runner, {"regex": pattern}, outcome(runner, "NU AM GĂSIT.")) == []
    assert check(runner, {"regex": pattern}, outcome(runner, "Cântărește 550 g.")) != []


def test_matcher_max_products(runner: ModuleType) -> None:
    assert check(runner, {"max_products": 3}, outcome(runner, products=[1, 2, 3])) == []
    assert check(runner, {"max_products": 2}, outcome(runner, products=[1, 2, 3])) != []
    assert check(runner, {"max_products": 0}, outcome(runner, products=None)) == []
    assert check(runner, {"max_products": 0}, outcome(runner, products=[1])) != []


def test_matcher_tools_called(runner: ModuleType) -> None:
    ran = outcome(runner, tools=["search_products", "get_product", "search_products"])
    assert check(runner, {"tools_called": ["search_products"]}, ran) == []
    assert (
        check(runner, {"tools_called": ["get_product", "search_products"]}, ran) == []
    )
    failures = check(runner, {"tools_called": ["get_reviews"]}, ran)
    assert len(failures) == 1
    assert "get_reviews" in failures[0]


def test_matcher_reports_every_failed_check(runner: ModuleType) -> None:
    failures = check(
        runner,
        {"contains": "uscător", "regex": "singurele", "max_products": 0},
        outcome(runner, "Nimic.", products=[1]),
    )
    assert len(failures) == 3


def test_a_turn_without_speech_fails(runner: ModuleType) -> None:
    """A limit or error outcome fails every turn, whatever it expects."""
    for status in ("limit", "error"):
        failures = check(
            runner,
            {"not_contains": "gratuit"},
            outcome(runner, None, status=status),
        )
        assert failures
        assert status in failures[0]


# --- evals stay manual (point 45) -----------------------------------------------------


def test_evals_stay_manual() -> None:
    pyproject = tomllib.loads((BACKEND_DIR / "pyproject.toml").read_text())
    assert pyproject["tool"]["pytest"]["ini_options"]["testpaths"] == ["tests"]
    assert RUNNER_PATH.is_file()
    assert not list(EVALS_DIR.rglob("test_*.py"))
    assert not list(EVALS_DIR.rglob("*_test.py"))
    for workflow in (REPO_DIR / ".github" / "workflows").glob("*.y*ml"):
        assert "evals" not in workflow.read_text(encoding="utf-8"), workflow.name
