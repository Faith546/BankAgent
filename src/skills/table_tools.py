"""Utilidades deterministas para construir tablas Pandas DataFrame desde DuckDB y Markdown."""

from __future__ import annotations

import re
from typing import Any

import pandas as pd

from src.skills.contracts import parse_response

_TABLE_REQUEST_RE = re.compile(
    r"\b(tabla|tablas|tabular|dataframe|en\s+tabla|cuadro\s+comparativo)\b",
    re.IGNORECASE,
)

# Claves frecuentes que contienen listas de registros tabulares en las tools del cubo
_TABULAR_LIST_KEYS: tuple[str, ...] = (
    "datos",
    "filas",
    "curva",
    "resultados",
    "por_segmento",
    "segmentos",
    "cohortes",
    "descomposicion",
    "periodos",
    "ranking",
)

# Claves de metadatos internos que no aportan como filas de una tabla ejecutiva
_SKIP_SCALAR_KEYS: frozenset[str] = frozenset(
    {
        "sql_ejecutado",
        "nota_madurez",
        "definicion",
        "filtros_aplicados",
        "proposito",
        "total_filas",
        "puntos_mob",
    }
)


def solicita_tabla(mensaje: str) -> bool:
    """Devuelve True si el usuario pidió explícitamente una tabla en su mensaje."""
    return bool(_TABLE_REQUEST_RE.search(mensaje or ""))


def dataframe_to_payload(df: pd.DataFrame, titulo: str = "") -> dict[str, Any]:
    """Serializa un DataFrame a un dict JSON-safe compatible con `chats_pasados/*.json`."""
    clean_df = df.where(pd.notna(df), None)
    return {
        "titulo": titulo,
        "encabezado": [str(col) for col in clean_df.columns],
        "filas": clean_df.values.tolist(),
    }


def _make_arrow_safe(df: pd.DataFrame) -> pd.DataFrame:
    """Asegura que columnas `object` con tipos mezclados (str + int/float) sean Arrow-safe."""
    out = df.copy()
    for col in out.columns:
        if out[col].dtype == object:
            non_null = [v for v in out[col] if v is not None and not pd.isna(v)]
            tipos = {type(v) for v in non_null}
            if len(tipos) > 1 or any(isinstance(v, (dict, list)) for v in non_null):
                out[col] = out[col].map(lambda v: "" if v is None or pd.isna(v) else str(v))
    return out


def payload_to_dataframe(payload: dict[str, Any]) -> pd.DataFrame:
    """Reconstruye un DataFrame de Pandas Arrow-safe desde el dict serializado."""
    cols = payload.get("encabezado") or []
    rows = payload.get("filas") or []
    return _make_arrow_safe(pd.DataFrame(rows, columns=cols))


def markdown_to_dataframe(md_table: str) -> pd.DataFrame | None:
    """Convierte una tabla Markdown (`| a | b |`) a `pd.DataFrame` (None si es inválida)."""
    lines = [ln.strip() for ln in (md_table or "").splitlines() if ln.strip().startswith("|")]
    if len(lines) < 3:
        return None

    def _split_row(line: str) -> list[str]:
        trimmed = line.strip()
        if trimmed.startswith("|"):
            trimmed = trimmed[1:]
        if trimmed.endswith("|"):
            trimmed = trimmed[:-1]
        return [cell.strip() for cell in trimmed.split("|")]

    header = _split_row(lines[0])
    sep_line = lines[1]
    if not re.match(r"^\s*\|?\s*:?-{3,}", sep_line):
        return None

    rows: list[list[str]] = []
    for ln in lines[2:]:
        cells = _split_row(ln)
        if len(cells) < len(header):
            cells.extend([""] * (len(header) - len(cells)))
        elif len(cells) > len(header):
            cells = cells[: len(header)]
        rows.append(cells)

    if not header or not rows:
        return None
    return pd.DataFrame(rows, columns=header)


def extraer_tablas_desde_tools(mensajes: list[Any]) -> list[dict[str, Any]]:
    """Extrae DataFrames serializados directamente de los JSON `status='ok'` de las tools."""
    tablas: list[dict[str, Any]] = []
    for msg in mensajes:
        tool_name = getattr(msg, "name", None)
        if not tool_name:
            continue
        resp = parse_response(getattr(msg, "content", ""))
        if resp is None or resp.status != "ok" or not isinstance(resp.data, dict):
            continue

        data = resp.data
        titulo_limpio = str(data.get("proposito") or "").strip()
        extracted_list = False
        # Primero busca en las claves conocidas; luego en cualquier lista de dicts
        candidate_keys = list(_TABULAR_LIST_KEYS) + [
            k for k in data if k not in _TABULAR_LIST_KEYS
        ]
        for key in candidate_keys:
            val = data.get(key)
            if isinstance(val, list) and val and all(isinstance(r, dict) for r in val):
                df = pd.DataFrame(val)
                tablas.append(dataframe_to_payload(df, titulo=titulo_limpio))
                extracted_list = True
                break

        if not extracted_list:
            # Resumen clave-valor de métricas escalares (ej. obtener_resumen_portafolio)
            rows = [
                {"Métrica": k, "Valor": v}
                for k, v in data.items()
                if k not in _SKIP_SCALAR_KEYS and isinstance(v, (int, float, str, bool))
            ]
            if len(rows) >= 2:
                df = pd.DataFrame(rows)
                tablas.append(dataframe_to_payload(df, titulo=titulo_limpio))

    return tablas
