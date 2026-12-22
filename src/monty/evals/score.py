"""Score a captured transcript against the 20 recipe prompts."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import cast

PASS_AT = 18
CASE_COUNT = 20
RECIPES = frozenset({"fleet-check", "camera", "sensor-switch", "two-pi-relay"})
PROMPT_FIELDS = frozenset({"id", "recipe", "prompt", "expect"})
CALL_FIELDS = frozenset({"tool", "args"})
PRESET_FILES = ("openclaw.json", "openclaw.scaleway.json")


class EvalError(Exception):
    pass


@dataclass(frozen=True)
class ExpectedCall:
    tool: str
    args: Mapping[str, object] | None = None


@dataclass(frozen=True)
class PromptCase:
    id: str
    recipe: str
    prompt: str
    expect: tuple[ExpectedCall, ...]


@dataclass(frozen=True)
class Call:
    tool: str
    args: Mapping[str, object] | None = None


@dataclass(frozen=True)
class Transcript:
    preset: str
    cases: Mapping[str, tuple[Call, ...]]


@dataclass(frozen=True)
class CaseResult:
    id: str
    correct: bool
    detail: str


@dataclass(frozen=True)
class PresetScore:
    preset: str
    correct: int
    total: int
    passed: bool
    results: tuple[CaseResult, ...]


def load_prompts(path: str | Path) -> tuple[PromptCase, ...]:
    document = _read_json(Path(path))
    if not isinstance(document, list):
        raise EvalError("prompts must be a list")
    items = cast("list[object]", document)
    if len(items) != CASE_COUNT:
        raise EvalError(f"expected {CASE_COUNT} prompts, got {len(items)}")
    seen: set[str] = set()
    return tuple(
        _prompt_case(item, index, seen) for index, item in enumerate(items, start=1)
    )


def load_transcript(path: str | Path) -> Transcript:
    fields = _object(_read_json(Path(path)), "transcript")
    if "preset" not in fields:
        raise EvalError("transcript is missing preset")
    preset = fields["preset"]
    if not isinstance(preset, str) or preset == "":
        raise EvalError("transcript preset must be a non-empty string")
    if "cases" not in fields:
        raise EvalError("transcript is missing cases")
    case_fields = _object(fields["cases"], "transcript cases")
    cases = {
        case_id: _transcript_calls(calls, case_id)
        for case_id, calls in case_fields.items()
    }
    return Transcript(preset, cases)


def preset_ids(presets_dir: str | Path) -> tuple[str, ...]:
    directory = Path(presets_dir)
    found: list[str] = []
    for filename in PRESET_FILES:
        document = _read_json(directory / filename)
        fields = _object(document, filename)
        found.append(_provider_id(fields, filename))
        _require_image_primary(fields, filename)
    return tuple(sorted(found))


def score_transcript(
    cases: Sequence[PromptCase], transcript: Transcript
) -> PresetScore:
    known = {case.id for case in cases}
    for case_id in transcript.cases:
        if case_id not in known:
            raise EvalError(f"unknown case id {case_id}")
    results: list[CaseResult] = []
    for case in cases:
        calls = transcript.cases.get(case.id)
        if calls is None:
            results.append(CaseResult(case.id, False, f"{case.id}: missing case"))
            continue
        detail = _case_detail(case, calls)
        results.append(CaseResult(case.id, detail is None, detail or ""))
    correct = sum(1 for result in results if result.correct)
    return PresetScore(
        preset=transcript.preset,
        correct=correct,
        total=len(results),
        passed=correct >= PASS_AT,
        results=tuple(results),
    )


def format_score(score: PresetScore) -> str:
    outcome = "pass" if score.passed else "fail"
    return f"{score.preset} {score.correct}/{CASE_COUNT} {outcome}"


def _prompt_case(value: object, index: int, seen: set[str]) -> PromptCase:
    fields = _object(value, f"prompt {index}")
    unknown = fields.keys() - PROMPT_FIELDS
    if unknown:
        names = ", ".join(sorted(unknown))
        raise EvalError(f"prompt {index} has unknown field {names}")
    missing = PROMPT_FIELDS - fields.keys()
    if missing:
        names = ", ".join(sorted(missing))
        raise EvalError(f"prompt {index} is missing {names}")
    identifier = fields["id"]
    if not isinstance(identifier, str) or identifier == "":
        raise EvalError(f"prompt {index} id must be a non-empty string")
    if identifier in seen:
        raise EvalError(f"duplicate prompt id {identifier}")
    seen.add(identifier)
    recipe = fields["recipe"]
    allowed = ", ".join(sorted(RECIPES))
    if not isinstance(recipe, str) or recipe not in RECIPES:
        raise EvalError(f"prompt {identifier} recipe must be one of {allowed}")
    prompt = fields["prompt"]
    if not isinstance(prompt, str):
        raise EvalError(f"prompt {identifier} prompt must be a string")
    expect_raw = fields["expect"]
    if not isinstance(expect_raw, list):
        raise EvalError(f"prompt {identifier} expect must be a list")
    items = cast("list[object]", expect_raw)
    expect = tuple(
        _expected_call(item, f"prompt {identifier} call {call_index}")
        for call_index, item in enumerate(items, start=1)
    )
    return PromptCase(identifier, recipe, prompt, expect)


def _expected_call(value: object, where: str) -> ExpectedCall:
    fields = _object(value, where)
    unknown = fields.keys() - CALL_FIELDS
    if unknown:
        names = ", ".join(sorted(unknown))
        raise EvalError(f"{where} has unknown field {names}")
    if "tool" not in fields:
        raise EvalError(f"{where} is missing tool")
    tool = fields["tool"]
    if not isinstance(tool, str) or tool == "":
        raise EvalError(f"{where} tool must be a non-empty string")
    if "args" not in fields:
        return ExpectedCall(tool)
    return ExpectedCall(tool, _freeze_args(fields["args"], where))


def _transcript_calls(value: object, case_id: str) -> tuple[Call, ...]:
    if not isinstance(value, list):
        raise EvalError(f"transcript case {case_id} must be a list")
    items = cast("list[object]", value)
    return tuple(
        _transcript_call(item, f"transcript case {case_id} call {index}")
        for index, item in enumerate(items, start=1)
    )


def _transcript_call(value: object, where: str) -> Call:
    fields = _object(value, where)
    if "tool" not in fields:
        raise EvalError(f"{where} is missing tool")
    tool = fields["tool"]
    if not isinstance(tool, str):
        raise EvalError(f"{where} tool must be a string")
    if "args" not in fields:
        return Call(tool)
    return Call(tool, _freeze_args(fields["args"], where))


def _case_detail(case: PromptCase, calls: tuple[Call, ...]) -> str | None:
    for index, expected in enumerate(case.expect):
        if index >= len(calls):
            return f"{case.id}: missing call"
        detail = _call_detail(case.id, expected, calls[index])
        if detail is not None:
            return detail
    if len(calls) > len(case.expect):
        return f"{case.id}: extra call"
    return None


def _call_detail(case_id: str, expected: ExpectedCall, actual: Call) -> str | None:
    if expected.tool != actual.tool:
        return f"{case_id}: expected {expected.tool}, got {actual.tool}"
    if expected.args is None:
        return None
    actual_args = actual.args
    for key, value in expected.args.items():
        if actual_args is None or key not in actual_args:
            return f"{case_id}: expected {expected.tool} arg {key}, missing"
        found = actual_args[key]
        if not _same(value, found):
            return (
                f"{case_id}: expected {expected.tool} arg {key} "
                f"{value!r}, got {found!r}"
            )
    return None


def _same(expected: object, actual: object) -> bool:
    if type(expected) is not type(actual):
        return False
    if isinstance(expected, dict):
        left = cast("dict[str, object]", expected)
        right = cast("dict[str, object]", actual)
        if left.keys() != right.keys():
            return False
        return all(_same(left[key], right[key]) for key in left)
    if isinstance(expected, list):
        left_list = cast("list[object]", expected)
        right_list = cast("list[object]", actual)
        if len(left_list) != len(right_list):
            return False
        return all(
            _same(left_list[index], right_list[index])
            for index in range(len(left_list))
        )
    return expected == actual


def _provider_id(document: dict[str, object], name: str) -> str:
    providers = _fields(_nested(document, ("models", "providers")))
    if providers is None or len(providers) != 1:
        raise EvalError(f"{name} must contain exactly one models.providers key")
    provider_id = next(iter(providers))
    if provider_id == "":
        raise EvalError(f"{name} provider id must be a non-empty string")
    return provider_id


def _require_image_primary(document: dict[str, object], name: str) -> None:
    primary = _nested(document, ("agents", "defaults", "imageModel", "primary"))
    if not isinstance(primary, str) or primary == "":
        raise EvalError(
            f"{name} agents.defaults.imageModel.primary must be a non-empty string"
        )


def _nested(document: dict[str, object], keys: tuple[str, ...]) -> object:
    node: object = document
    for key in keys:
        fields = _fields(node)
        if fields is None or key not in fields:
            return None
        node = fields[key]
    return node


def _fields(value: object) -> dict[str, object] | None:
    if not isinstance(value, dict):
        return None
    return cast("dict[str, object]", value)


def _freeze_args(value: object, where: str) -> Mapping[str, object]:
    return MappingProxyType(_object(value, f"{where} args"))


def _object(value: object, what: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise EvalError(f"{what} must be an object")
    result: dict[str, object] = {}
    for key, item in cast("dict[object, object]", value).items():
        if not isinstance(key, str):
            raise EvalError(f"{what} keys must be strings")
        result[key] = item
    return result


def _read_json(path: Path) -> object:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise EvalError(f"cannot read {path}: {error}") from error
    try:
        return cast("object", json.loads(text))
    except json.JSONDecodeError as error:
        raise EvalError(f"malformed JSON in {path}: {error}") from error
