"""Pruebas del contrato común de respuesta de las tools (`src/skills/contracts.py`)."""

import json

import pytest
from pydantic import BaseModel, ValidationError

from src.skills.contracts import (
    ErrorCode,
    ToolResponse,
    empty,
    fail,
    ok,
    parse_response,
    safe_tool,
)


def test_envelope_ok_keeps_data_keys_and_three_top_level_keys() -> None:
    payload = json.loads(ok({"cuentas_iniciales_mob0": 28152, "ncl_rate_pct": 8.56}))
    assert list(payload) == ["status", "data", "error"]
    assert payload["status"] == "ok"
    assert payload["data"] == {"cuentas_iniciales_mob0": 28152, "ncl_rate_pct": 8.56}
    assert payload["error"] is None


def test_envelope_keeps_non_ascii_text_readable() -> None:
    assert "Clásica" in ok({"nota": "Clásica"})


def test_envelope_empty_has_no_rows_code_and_extra_fields() -> None:
    payload = json.loads(empty("No rows matched.", filtros={"product": "Oro", "mob_min": 6}))
    assert payload["status"] == "empty"
    assert payload["data"] is None
    assert payload["error"]["code"] == "NO_ROWS"
    assert payload["error"]["filtros"] == {"product": "Oro", "mob_min": 6}


def test_envelope_error_with_param_and_disponibles() -> None:
    raw = fail(
        ErrorCode.INVALID_FILTER,
        "Invalid product 'Clásica'.",
        param="product",
        disponibles=["Clasica", "Oro"],
    )
    payload = json.loads(raw)
    assert payload["status"] == "error"
    assert payload["data"] is None
    assert payload["error"] == {
        "code": "INVALID_FILTER",
        "message": "Invalid product 'Clásica'.",
        "param": "product",
        "disponibles": ["Clasica", "Oro"],
    }


def test_envelope_error_omits_empty_optional_fields() -> None:
    payload = json.loads(fail(ErrorCode.DB_ERROR, "Binder Error."))
    assert payload["error"] == {"code": "DB_ERROR", "message": "Binder Error."}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"status": "ok"},  # falta data
        {"status": "ok", "data": {"a": 1}, "error": {"code": "X", "message": "m"}},
        {"status": "error", "data": {"a": 1}, "error": {"code": "X", "message": "m"}},
        {"status": "error"},  # falta error
        {"status": "empty"},  # falta error
        {"status": "desconocido", "data": {}},
    ],
)
def test_envelope_rejects_inconsistent_combinations(kwargs: dict) -> None:
    with pytest.raises(ValidationError):
        ToolResponse(**kwargs)


def test_envelope_parse_response_reads_new_contract() -> None:
    parsed = parse_response(ok({"x": 1}))
    assert parsed is not None and parsed.status == "ok" and parsed.data == {"x": 1}

    parsed_err = parse_response(fail(ErrorCode.UNKNOWN_TOOL, "no existe", disponibles=["a"]))
    assert parsed_err is not None and parsed_err.error is not None
    assert parsed_err.error.disponibles == ["a"]


@pytest.mark.parametrize(
    "raw",
    [
        "no es json",
        '{"error": "formato viejo"}',
        '{"ncl_rate_pct": 8.56}',
        '{"status": "ok"}',
        "[]",
        None,
    ],
)
def test_envelope_parse_response_returns_none_for_other_shapes(raw) -> None:
    assert parse_response(raw) is None


def test_safe_tool_passes_normal_result_unchanged_and_keeps_metadata() -> None:
    @safe_tool
    def demo(x: int) -> str:
        """Demo docstring."""
        return ok({"x": x})

    assert demo(3) == ok({"x": 3})
    assert demo.__name__ == "demo"
    assert demo.__doc__ == "Demo docstring."


def test_safe_tool_turns_unexpected_exception_into_internal_error() -> None:
    @safe_tool
    def boom() -> str:
        raise RuntimeError("duckdb se cayó")

    payload = json.loads(boom())
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "INTERNAL_ERROR"
    assert "RuntimeError" in payload["error"]["message"]
    assert payload["error"]["tool"] == "boom"


def test_safe_tool_turns_validation_error_into_invalid_arguments() -> None:
    class Entrada(BaseModel):
        n: int

    @safe_tool
    def valida() -> str:
        Entrada(n="no es numero")
        return ok({})

    payload = json.loads(valida())
    assert payload["error"]["code"] == "INVALID_ARGUMENTS"
    assert payload["error"]["details"][0]["loc"] == "n"


def test_safe_tool_works_under_langchain_tool_decorator() -> None:
    tool = pytest.importorskip("langchain_core.tools").tool

    class Entrada(BaseModel):
        x: int

    @tool(args_schema=Entrada)
    @safe_tool
    def demo(x: int) -> str:
        """Demo tool."""
        if x < 0:
            raise RuntimeError("boom")
        return ok({"x": x})

    good = parse_response(demo.invoke({"x": 2}))
    assert good is not None and good.status == "ok"
    bad = parse_response(demo.invoke({"x": -1}))
    assert bad is not None and bad.error is not None
    assert bad.error.code == "INTERNAL_ERROR"
