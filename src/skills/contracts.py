"""Contrato común de respuesta de las tools del agente (sobre `status` / `data` / `error`).

Toda tool responde un JSON con la misma forma, para que el LLM, el grafo y las pruebas lean
siempre los mismos campos:

    {"status": "ok",    "data": {...}, "error": null}
    {"status": "empty", "data": null,  "error": {"code": "NO_ROWS", "message": "..."}}
    {"status": "error", "data": null,  "error": {"code": "INVALID_FILTER", "message": "...",
                                                 "param": "product", "disponibles": [...]}}

Las claves dentro de `data` no cambian (son las de cada tool), para no romper el guardrail
numérico, los reportes ni el prompt. Ninguna tool debe lanzar excepciones hacia el LLM:
`safe_tool` convierte cualquier excepción inesperada en un error estructurado.
"""

import functools
import json
from collections.abc import Callable
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator


class ErrorCode(StrEnum):
    """Códigos de error estables (el LLM y las pruebas dependen de ellos, no del texto)."""

    INVALID_FILTER = "INVALID_FILTER"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
    UNPARSEABLE_ARGS = "UNPARSEABLE_ARGS"
    INVALID_SQL = "INVALID_SQL"
    DB_ERROR = "DB_ERROR"
    NO_ROWS = "NO_ROWS"
    RAG_UNAVAILABLE = "RAG_UNAVAILABLE"
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    REPEATED_CALL = "REPEATED_CALL"
    OUT_OF_DOMAIN = "OUT_OF_DOMAIN"
    SANDBOX_VIOLATION = "SANDBOX_VIOLATION"
    INVALID_CONTRACT = "INVALID_CONTRACT"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class ToolError(BaseModel):
    """Detalle de un error o de un resultado vacío; admite campos extra (filtros, sql, etc.)."""

    model_config = ConfigDict(extra="allow")

    code: str
    message: str
    param: str | None = None
    disponibles: list[Any] | None = None


class ToolResponse(BaseModel):
    """Sobre único de respuesta: `ok` lleva `data`; `empty` y `error` llevan `error`."""

    status: Literal["ok", "empty", "error"]
    data: dict[str, Any] | None = None
    error: ToolError | None = None

    @model_validator(mode="after")
    def _check_shape(self) -> "ToolResponse":
        if self.status == "ok":
            if self.data is None or self.error is not None:
                raise ValueError("status 'ok' requires `data` and no `error`.")
        elif self.error is None or self.data is not None:
            raise ValueError(f"status '{self.status}' requires `error` and no `data`.")
        return self

    def to_json(self) -> str:
        """Serializa con las tres claves siempre presentes y sin campos de error vacíos."""
        payload = {
            "status": self.status,
            "data": self.data,
            "error": self.error.model_dump(mode="json", exclude_none=True) if self.error else None,
        }
        # default=str evita que un Decimal o una fecha tumben la serialización
        return json.dumps(payload, ensure_ascii=False, default=str)


def ok(data: dict[str, Any]) -> str:
    """Respuesta exitosa. `data` conserva las claves propias de cada tool."""
    return ToolResponse(status="ok", data=data).to_json()


def empty(message: str, **extra: Any) -> str:
    """Consulta válida sin resultados (por ejemplo, filtros sin filas). Usa el código NO_ROWS."""
    error = ToolError(code=ErrorCode.NO_ROWS, message=message, **extra)
    return ToolResponse(status="empty", error=error).to_json()


def fail(code: ErrorCode | str, message: str, **extra: Any) -> str:
    """Error estructurado. `extra` admite `param`, `disponibles` y cualquier dato de apoyo."""
    error = ToolError(code=str(code), message=message, **extra)
    return ToolResponse(status="error", error=error).to_json()


def parse_response(raw: str | dict[str, Any]) -> ToolResponse | None:
    """Lee una respuesta con el contrato nuevo; devuelve None si no tiene esa forma."""
    try:
        payload = json.loads(raw) if isinstance(raw, str) else raw
        return ToolResponse.model_validate(payload)
    except (ValueError, TypeError):  # JSON inválido o ValidationError (subclase de ValueError)
        return None


def _validation_details(exc: ValidationError) -> list[dict[str, str]]:
    return [{"loc": ".".join(str(p) for p in e["loc"]), "msg": e["msg"]} for e in exc.errors()]


def safe_tool(func: Callable[..., str]) -> Callable[..., str]:
    """Decorador para el cuerpo de una tool: ninguna excepción llega al LLM sin estructura.

    Se coloca debajo de `@tool(...)`. Si la función responde normalmente, su resultado pasa
    sin cambios; si lanza una excepción, devuelve un `status: "error"` con el contrato común.
    """

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> str:
        try:
            return func(*args, **kwargs)
        except ValidationError as exc:
            return fail(
                ErrorCode.INVALID_ARGUMENTS,
                f"Invalid arguments for `{func.__name__}`.",
                details=_validation_details(exc),
            )
        except Exception as exc:  # noqa: BLE001  (frontera con el LLM: nunca propagar)
            return fail(
                ErrorCode.INTERNAL_ERROR,
                f"{type(exc).__name__}: {str(exc)[:300]}",
                tool=func.__name__,
            )

    return wrapper
