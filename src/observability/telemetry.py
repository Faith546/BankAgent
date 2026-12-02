"""Telemetría estructurada ML y DevOps en JSONL (`data/state/telemetry.jsonl`).

Registra cada ejecución (modelo, ruta, tokens, latencias, bytes transferidos, tools y
guardrails), calcula agregados para comparar modelos (`qwen3.5:4b` vs. `qwen3.5:9b`)
y verifica la salud de conexiones locales (Ollama, DuckDB, ChromaDB, SQLite).
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
from pydantic import BaseModel, Field

from src.config import (
    CHECKPOINTS_DB_PATH,
    CHROMADB_DIR,
    DUCKDB_PATH,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
    OLLAMA_NUM_CTX,
    TELEMETRY_LOG_PATH,
)

_LOG_LOCK = threading.Lock()


class TelemetryEvent(BaseModel):
    """Contrato estructurado de un evento ML/DevOps en `telemetry.jsonl`."""

    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    source: str = Field(default="chat", description="Origen: chat, dictamen, benchmark.")
    route: str = Field(default="agente", description="Ruta: agente, conversacion, reporte, etc.")
    case_id: str = Field(default="")
    chat_id: str = Field(default="")
    model: str = Field(default="")
    ollama_url: str = Field(default=OLLAMA_BASE_URL)
    status: str = Field(default="ok")
    error_type: str = Field(default="")
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    num_ctx: int = Field(default=OLLAMA_NUM_CTX, ge=1)
    ctx_usage_pct: float = Field(default=0.0, ge=0.0)
    tokens_per_sec: float = Field(default=0.0, ge=0.0)
    total_latency_s: float = Field(default=0.0, ge=0.0)
    llm_latency_s: float = Field(default=0.0, ge=0.0)
    tool_latency_s: float = Field(default=0.0, ge=0.0)
    turns: int = Field(default=0, ge=0)
    llm_calls: int = Field(default=0, ge=0)
    tools_called: list[str] = Field(default_factory=list)
    tool_errors: int = Field(default=0, ge=0)
    db_queries_count: int = Field(default=0, ge=0)
    db_rows_returned: int = Field(default=0, ge=0)
    payload_in_bytes: int = Field(default=0, ge=0)
    payload_out_bytes: int = Field(default=0, ge=0)
    guardrail_passed: bool = Field(default=True)
    guardrail_retries: int = Field(default=0, ge=0)
    guardrail_issues: list[str] = Field(default_factory=list)


def log_telemetry_event(
    event: TelemetryEvent | dict[str, Any],
    log_path: Path | None = None,
) -> TelemetryEvent:
    """Valida y escribe un evento como una línea JSON atómica en `telemetry.jsonl`."""
    parsed = event if isinstance(event, TelemetryEvent) else TelemetryEvent.model_validate(event)
    total_tok = parsed.total_tokens or (parsed.prompt_tokens + parsed.completion_tokens)
    ctx_pct = round((parsed.prompt_tokens / max(parsed.num_ctx, 1)) * 100.0, 2)
    tps = (
        round(parsed.completion_tokens / parsed.llm_latency_s, 2)
        if parsed.llm_latency_s > 0 and parsed.completion_tokens > 0
        else (
            round(parsed.completion_tokens / parsed.total_latency_s, 2)
            if parsed.total_latency_s > 0 and parsed.completion_tokens > 0
            else 0.0
        )
    )
    enriched = parsed.model_copy(
        update={
            "total_tokens": total_tok,
            "ctx_usage_pct": parsed.ctx_usage_pct or ctx_pct,
            "tokens_per_sec": parsed.tokens_per_sec or tps,
        }
    )

    target = log_path or TELEMETRY_LOG_PATH
    line = json.dumps(enriched.model_dump(mode="json"), ensure_ascii=False)
    with _LOG_LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    return enriched


def load_telemetry_events(
    log_path: Path | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Lee eventos válidos desde `telemetry.jsonl` ignorando líneas corruptas."""
    target = log_path or TELEMETRY_LOG_PATH
    if not target.exists():
        return []

    events: list[dict[str, Any]] = []
    try:
        raw_lines = target.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []

    for line in raw_lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict):
                events.append(obj)
        except json.JSONDecodeError:
            continue

    if limit is not None and limit > 0:
        return events[-limit:]
    return events


def load_telemetry_dataframe(log_path: Path | None = None) -> pd.DataFrame:
    """Carga el log de telemetría como DataFrame de Pandas listo para análisis y gráficas."""
    events = load_telemetry_events(log_path=log_path)
    if not events:
        return pd.DataFrame(columns=list(TelemetryEvent.model_fields.keys()))

    df = pd.DataFrame(events)
    if "timestamp" in df.columns:
        df["timestamp_dt"] = pd.to_datetime(df["timestamp"], errors="coerce", utc=True)
    for col in (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "num_ctx",
        "turns",
        "llm_calls",
        "tool_errors",
        "db_queries_count",
        "db_rows_returned",
        "payload_in_bytes",
        "payload_out_bytes",
        "guardrail_retries",
    ):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).astype(int)
    for col in (
        "ctx_usage_pct",
        "tokens_per_sec",
        "total_latency_s",
        "llm_latency_s",
        "tool_latency_s",
    ):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0).astype(float)
    if "guardrail_passed" in df.columns:
        df["guardrail_passed"] = df["guardrail_passed"].fillna(True).astype(bool)
    return df


def summarize_telemetry(df: pd.DataFrame) -> dict[str, Any]:
    """Calcula KPIs globales de ML y DevOps (p50/p95, tokens, transferencia, guardrails)."""
    if df.empty:
        return {
            "total_events": 0,
            "success_rate_pct": 100.0,
            "total_tokens": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "avg_tokens_per_sec": 0.0,
            "max_ctx_usage_pct": 0.0,
            "latency_p50_s": 0.0,
            "latency_p95_s": 0.0,
            "transfer_total_kb": 0.0,
            "transfer_in_kb": 0.0,
            "transfer_out_kb": 0.0,
            "db_queries_total": 0,
            "db_rows_total": 0,
            "guardrail_pass_rate_pct": 100.0,
            "tool_error_rate_pct": 0.0,
        }

    total_events = len(df)
    ok_events = int((df["status"] == "ok").sum()) if "status" in df.columns else total_events
    latencies = df["total_latency_s"]
    tps_valid = df.loc[df["tokens_per_sec"] > 0, "tokens_per_sec"]
    in_bytes = int(df["payload_in_bytes"].sum())
    out_bytes = int(df["payload_out_bytes"].sum())

    total_tool_calls = (
        int(df["tools_called"].apply(lambda x: len(x) if isinstance(x, list) else 0).sum())
        if "tools_called" in df.columns
        else 0
    )
    total_tool_errors = int(df["tool_errors"].sum()) if "tool_errors" in df.columns else 0
    gr_passed = int(df["guardrail_passed"].sum()) if "guardrail_passed" in df.columns else 0

    return {
        "total_events": total_events,
        "success_rate_pct": round((ok_events / total_events) * 100.0, 1),
        "total_tokens": int(df["total_tokens"].sum()),
        "prompt_tokens": int(df["prompt_tokens"].sum()),
        "completion_tokens": int(df["completion_tokens"].sum()),
        "avg_tokens_per_sec": round(float(tps_valid.mean()), 2) if not tps_valid.empty else 0.0,
        "max_ctx_usage_pct": round(float(df["ctx_usage_pct"].max()), 1),
        "latency_p50_s": round(float(latencies.quantile(0.50)), 2),
        "latency_p95_s": round(float(latencies.quantile(0.95)), 2),
        "transfer_total_kb": round((in_bytes + out_bytes) / 1024.0, 2),
        "transfer_in_kb": round(in_bytes / 1024.0, 2),
        "transfer_out_kb": round(out_bytes / 1024.0, 2),
        "db_queries_total": int(df["db_queries_count"].sum()),
        "db_rows_total": int(df["db_rows_returned"].sum()),
        "guardrail_pass_rate_pct": round((gr_passed / total_events) * 100.0, 1),
        "tool_error_rate_pct": (
            round((total_tool_errors / total_tool_calls) * 100.0, 1)
            if total_tool_calls > 0
            else 0.0
        ),
    }


def compare_models_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Agrupa consumo de tokens, velocidad, latencia y guardrails por modelo (ej. 4b vs 9b)."""
    if df.empty or "model" not in df.columns:
        return pd.DataFrame(
            columns=[
                "Modelo",
                "Ejecuciones",
                "Tokens Entrada (prom)",
                "Tokens Salida (prom)",
                "Tokens Totales",
                "Velocidad (tok/s)",
                "Latencia p50 (s)",
                "Guardrail OK (%)",
                "Transferencia (KB)",
            ]
        )

    valid = df[df["model"].astype(str).str.strip() != ""].copy()
    if valid.empty:
        return pd.DataFrame()

    rows: list[dict[str, Any]] = []
    for model_name, grp in valid.groupby("model", sort=True):
        tps_pos = grp.loc[grp["tokens_per_sec"] > 0, "tokens_per_sec"]
        transfer_kb = (grp["payload_in_bytes"].sum() + grp["payload_out_bytes"].sum()) / 1024.0
        rows.append(
            {
                "Modelo": str(model_name),
                "Ejecuciones": int(len(grp)),
                "Tokens Entrada (prom)": round(float(grp["prompt_tokens"].mean()), 1),
                "Tokens Salida (prom)": round(float(grp["completion_tokens"].mean()), 1),
                "Tokens Totales": int(grp["total_tokens"].sum()),
                "Velocidad (tok/s)": round(float(tps_pos.mean()), 2) if not tps_pos.empty else 0.0,
                "Latencia p50 (s)": round(float(grp["total_latency_s"].quantile(0.50)), 2),
                "Guardrail OK (%)": round(float(grp["guardrail_passed"].mean()) * 100.0, 1),
                "Transferencia (KB)": round(float(transfer_kb), 2),
            }
        )
    return pd.DataFrame(rows)


def tool_usage_breakdown(df: pd.DataFrame) -> pd.DataFrame:
    """Cuenta cuántas veces se invocó cada tool en el log."""
    if df.empty or "tools_called" not in df.columns:
        return pd.DataFrame(columns=["Tool", "Invocaciones"])

    counts: dict[str, int] = {}
    for item in df["tools_called"]:
        if isinstance(item, list):
            for name in item:
                clean = str(name).strip()
                if clean:
                    counts[clean] = counts.get(clean, 0) + 1
    if not counts:
        return pd.DataFrame(columns=["Tool", "Invocaciones"])

    return pd.DataFrame(
        sorted(counts.items(), key=lambda kv: kv[1], reverse=True),
        columns=["Tool", "Invocaciones"],
    )


def _dir_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    if path.is_file():
        return round(path.stat().st_size / (1024 * 1024), 2)
    total = sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    return round(total / (1024 * 1024), 2)


_NON_CHAT_MODEL_TOKENS: tuple[str, ...] = ("embed", "nomic-", "qwen2.5vl", "llava", "moondream")


def _normalize_model_name(name: str) -> str:
    cleaned = str(name or "").strip()
    return cleaned[:-7] if cleaned.endswith(":latest") else cleaned


def list_installed_ollama_models(timeout_s: float = 1.5) -> tuple[bool, list[str]]:
    """Consulta `/api/tags` en `OLLAMA_BASE_URL` y devuelve `(online, modelos_instalados)`."""
    try:
        req = urllib.request.Request(f"{OLLAMA_BASE_URL}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310
            body = json.loads(resp.read().decode("utf-8"))
        models = sorted(
            {str(m.get("name", "")).strip() for m in body.get("models", []) if m.get("name")}
        )
        return True, models
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
        return False, []


def build_model_catalog(
    configured_models: dict[str, str],
    installed_models: list[str],
    ollama_online: bool = True,
) -> list[dict[str, Any]]:
    """Combina perfiles configurados (`OLLAMA_MODELOS`) con modelos detectados en Ollama.

    Conserva todos los perfiles configurados (ej. `qwen3.8:27b`), marcando `installed=False`
    cuando el modelo no está descargado para que la UI pueda mostrarlo bloqueado.
    """
    installed_norm = {_normalize_model_name(m) for m in installed_models}
    configured_norm = {_normalize_model_name(m) for m in configured_models.values()}

    catalog: list[dict[str, Any]] = []
    for label, model_name in configured_models.items():
        is_installed = ollama_online and (_normalize_model_name(model_name) in installed_norm)
        catalog.append(
            {
                "label": label,
                "model": model_name,
                "installed": is_installed,
                "tier": "configured",
            }
        )

    if ollama_online:
        for model_name in sorted(installed_models):
            norm = _normalize_model_name(model_name)
            lower = norm.lower()
            if norm in configured_norm:
                continue
            if any(tok in lower for tok in _NON_CHAT_MODEL_TOKENS):
                continue
            catalog.append(
                {
                    "label": model_name,
                    "model": model_name,
                    "installed": True,
                    "tier": "detected",
                }
            )
    return catalog


def resolve_available_model(
    requested_label: str,
    catalog: list[dict[str, Any]],
    fallback_model: str = OLLAMA_MODEL,
) -> tuple[str, str]:
    """Resuelve `(label_activo, nombre_modelo)` garantizando un modelo instalado si existe."""
    for entry in catalog:
        if entry["label"] == requested_label and entry["installed"]:
            return str(entry["label"]), str(entry["model"])

    for preferred in ("Normal", "Rápido"):
        for entry in catalog:
            if entry["label"] == preferred and entry["installed"]:
                return str(entry["label"]), str(entry["model"])

    for entry in catalog:
        if entry["installed"]:
            return str(entry["label"]), str(entry["model"])

    for entry in catalog:
        if entry["label"] == requested_label:
            return str(entry["label"]), str(entry["model"])

    return requested_label or "Normal", fallback_model


def check_devops_health(timeout_s: float = 2.0) -> dict[str, Any]:
    """Chequeo ligero de salud de conexiones locales (Ollama, DuckDB, ChromaDB y SQLite)."""
    # 1. Ollama local / remoto (/api/tags)
    ollama_status: dict[str, Any] = {
        "ok": False,
        "url": OLLAMA_BASE_URL,
        "latency_ms": 0.0,
        "models": [],
        "error": "",
    }
    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(f"{OLLAMA_BASE_URL}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310
            body = json.loads(resp.read().decode("utf-8"))
        ollama_status["ok"] = True
        ollama_status["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
        ollama_status["models"] = [
            m.get("name", "") for m in body.get("models", []) if m.get("name")
        ]
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        ollama_status["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
        ollama_status["error"] = str(exc)[:140]

    # 2. DuckDB (read_only=True)
    duck_status: dict[str, Any] = {
        "ok": False,
        "size_mb": _dir_size_mb(DUCKDB_PATH),
        "rows": 0,
        "latency_ms": 0.0,
        "error": "",
    }
    if DUCKDB_PATH.exists():
        t1 = time.perf_counter()
        try:
            con = duckdb.connect(str(DUCKDB_PATH), read_only=True)
            try:
                count_row = con.execute("SELECT COUNT(*) FROM v_cubo_metricas").fetchone()
                duck_status["rows"] = int(count_row[0]) if count_row else 0
                duck_status["ok"] = True
            finally:
                con.close()
        except Exception as exc:  # noqa: BLE001
            duck_status["error"] = str(exc)[:140]
        duck_status["latency_ms"] = round((time.perf_counter() - t1) * 1000.0, 1)
    else:
        duck_status["error"] = "cubo_banamex.duckdb no encontrado"

    # 3. ChromaDB y SQLite checkpoints
    chroma_status = {
        "ok": CHROMADB_DIR.exists(),
        "size_mb": _dir_size_mb(CHROMADB_DIR),
    }
    sqlite_status = {
        "ok": CHECKPOINTS_DB_PATH.exists(),
        "size_mb": _dir_size_mb(CHECKPOINTS_DB_PATH),
    }
    log_status = {
        "ok": TELEMETRY_LOG_PATH.exists(),
        "size_mb": _dir_size_mb(TELEMETRY_LOG_PATH),
    }

    return {
        "ollama": ollama_status,
        "duckdb": duck_status,
        "chromadb": chroma_status,
        "sqlite": sqlite_status,
        "telemetry_log": log_status,
    }


def log_graph_run(
    result: dict[str, Any],
    *,
    source: str,
    route: str = "agente",
    case_id: str = "",
    chat_id: str = "",
    prompt_text: str = "",
    total_latency_s: float = 0.0,
    log_path: Path | None = None,
) -> TelemetryEvent:
    """Extrae métricas ML/DevOps de la salida de `graph.invoke(...)` y la registra en JSONL."""
    from src.skills.contracts import parse_response

    tu = result.get("token_usage") or {}
    prompt_tokens = int(tu.get("total_prompt_tokens") or tu.get("prompt_eval_count") or 0)
    completion_tokens = int(tu.get("total_eval_tokens") or tu.get("eval_count") or 0)
    llm_lat = float(tu.get("total_llm_latency_s") or tu.get("last_latency_s") or 0.0)
    total_lat = max(round(total_latency_s, 2), llm_lat)
    tool_lat = round(max(total_lat - llm_lat, 0.0), 2)

    tools_called: list[str] = []
    tool_errors = 0
    db_rows = 0
    payload_out_bytes = len(str(result.get("draft_dictamen", "")).encode("utf-8"))
    for msg in result.get("messages", []):
        name = getattr(msg, "name", None)
        if not name:
            continue
        content = str(getattr(msg, "content", ""))
        tools_called.append(str(name))
        payload_out_bytes += len(content.encode("utf-8"))
        parsed = parse_response(content)
        if parsed is not None:
            if parsed.status == "error":
                tool_errors += 1
            elif parsed.status == "ok" and isinstance(parsed.data, dict):
                if isinstance(parsed.data.get("total_filas"), int):
                    db_rows += parsed.data["total_filas"]
                elif isinstance(parsed.data.get("puntos_mob"), int):
                    db_rows += parsed.data["puntos_mob"]
                elif isinstance(parsed.data.get("datos"), list):
                    db_rows += len(parsed.data["datos"])
                else:
                    db_rows += 1

    event = TelemetryEvent(
        source=source,
        route=route,
        case_id=case_id or str(result.get("case_id", "")),
        chat_id=chat_id,
        model=str(result.get("modelo", "")),
        ollama_url=OLLAMA_BASE_URL,
        status="ok",
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        num_ctx=int(tu.get("num_ctx") or OLLAMA_NUM_CTX),
        total_latency_s=total_lat,
        llm_latency_s=round(llm_lat, 2),
        tool_latency_s=tool_lat,
        turns=int(result.get("turn_count", 0)),
        llm_calls=int(tu.get("total_calls", 0)),
        tools_called=tools_called,
        tool_errors=tool_errors,
        db_queries_count=len(result.get("sql_queries") or []),
        db_rows_returned=db_rows,
        payload_in_bytes=len(prompt_text.encode("utf-8")),
        payload_out_bytes=payload_out_bytes,
        guardrail_passed=bool(result.get("guardrail_passed", True)),
        guardrail_retries=int(result.get("retry_count", 0)),
        guardrail_issues=list(result.get("guardrail_issues") or []),
    )
    return log_telemetry_event(event, log_path=log_path)
