"""Pruebas unitarias offline para observabilidad ML, DevOps y análisis de tokens."""

from __future__ import annotations

from pathlib import Path

from langchain_core.messages import ToolMessage

from src.observability.telemetry import (
    TelemetryEvent,
    compare_models_summary,
    load_telemetry_dataframe,
    load_telemetry_events,
    log_graph_run,
    log_telemetry_event,
    summarize_telemetry,
    tool_usage_breakdown,
)
from src.skills.contracts import ErrorCode, fail, ok


def test_log_and_load_telemetry_enriches_metrics_and_ignores_corrupt_lines(tmp_path: Path) -> None:
    log_file = tmp_path / "telemetry.jsonl"
    ev = log_telemetry_event(
        TelemetryEvent(
            source="chat",
            route="agente",
            model="qwen3.5:9b",
            prompt_tokens=2000,
            completion_tokens=200,
            num_ctx=16384,
            total_latency_s=10.0,
            llm_latency_s=8.0,
            payload_in_bytes=1024,
            payload_out_bytes=2048,
            tools_called=["obtener_resumen_portafolio"],
            db_queries_count=1,
            db_rows_returned=1,
        ),
        log_path=log_file,
    )
    assert ev.total_tokens == 2200
    assert ev.tokens_per_sec == 25.0
    assert ev.ctx_usage_pct > 12.0

    # Inyectamos una línea corrupta para verificar resiliencia
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write("{linea rota\n")

    loaded = load_telemetry_events(log_path=log_file)
    assert len(loaded) == 1
    assert loaded[0]["model"] == "qwen3.5:9b"


def test_summarize_and_compare_4b_vs_9b_models(tmp_path: Path) -> None:
    log_file = tmp_path / "telemetry.jsonl"
    log_telemetry_event(
        {
            "model": "qwen3.5:4b",
            "route": "agente",
            "prompt_tokens": 1800,
            "completion_tokens": 150,
            "total_latency_s": 4.0,
            "llm_latency_s": 3.0,
            "payload_in_bytes": 512,
            "payload_out_bytes": 1536,
            "tools_called": ["obtener_resumen_portafolio"],
            "tool_errors": 0,
            "db_queries_count": 1,
            "db_rows_returned": 1,
            "guardrail_passed": True,
        },
        log_path=log_file,
    )
    log_telemetry_event(
        {
            "model": "qwen3.5:9b",
            "route": "agente",
            "prompt_tokens": 2100,
            "completion_tokens": 250,
            "total_latency_s": 12.0,
            "llm_latency_s": 10.0,
            "payload_in_bytes": 1024,
            "payload_out_bytes": 3072,
            "tools_called": ["obtener_resumen_portafolio", "consultar_politica_riesgo"],
            "tool_errors": 1,
            "db_queries_count": 2,
            "db_rows_returned": 15,
            "guardrail_passed": False,
        },
        log_path=log_file,
    )

    df = load_telemetry_dataframe(log_path=log_file)
    summary = summarize_telemetry(df)
    assert summary["total_events"] == 2
    assert summary["total_tokens"] == 4300
    assert summary["db_queries_total"] == 3
    assert summary["db_rows_total"] == 16
    assert summary["guardrail_pass_rate_pct"] == 50.0
    assert summary["transfer_total_kb"] == 6.0

    comp = compare_models_summary(df)
    assert list(comp["Modelo"]) == ["qwen3.5:4b", "qwen3.5:9b"]
    assert comp.loc[comp["Modelo"] == "qwen3.5:4b", "Velocidad (tok/s)"].iloc[0] == 50.0
    assert comp.loc[comp["Modelo"] == "qwen3.5:9b", "Velocidad (tok/s)"].iloc[0] == 25.0

    tools_df = tool_usage_breakdown(df)
    assert tools_df.iloc[0]["Tool"] == "obtener_resumen_portafolio"
    assert tools_df.iloc[0]["Invocaciones"] == 2


def test_log_graph_run_extracts_tokens_tools_and_errors(tmp_path: Path) -> None:
    log_file = tmp_path / "telemetry.jsonl"
    fake_result = {
        "case_id": "CASO-2026-0001",
        "modelo": "qwen3.5:9b",
        "turn_count": 2,
        "retry_count": 0,
        "guardrail_passed": True,
        "guardrail_issues": [],
        "sql_queries": ["SELECT * FROM v_cubo_metricas LIMIT 10"],
        "draft_dictamen": "Resumen verificado del segmento.",
        "token_usage": {
            "prompt_eval_count": 2500,
            "eval_count": 120,
            "total_prompt_tokens": 4800,
            "total_eval_tokens": 220,
            "total_calls": 2,
            "last_latency_s": 5.0,
            "total_llm_latency_s": 9.5,
            "num_ctx": 16384,
        },
        "messages": [
            ToolMessage(
                tool_call_id="c1",
                name="ejecutar_sql_select_seguro",
                content=ok({"total_filas": 10, "datos": [{"a": 1}]}),
            ),
            ToolMessage(
                tool_call_id="c2",
                name="obtener_resumen_portafolio",
                content=fail(ErrorCode.INVALID_FILTER, "Bad filter"),
            ),
        ],
    }

    ev = log_graph_run(
        fake_result,
        source="dictamen",
        route="dictamen",
        prompt_text="Analiza segmento TMK",
        total_latency_s=11.0,
        log_path=log_file,
    )
    assert ev.prompt_tokens == 4800
    assert ev.completion_tokens == 220
    assert ev.tool_errors == 1
    assert ev.db_rows_returned == 10
    assert ev.tool_latency_s == 1.5
    assert ev.tools_called == ["ejecutar_sql_select_seguro", "obtener_resumen_portafolio"]
