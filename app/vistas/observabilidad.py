"""Página de Métricas ML, DevOps y Análisis de Tokens (`qwen3.5:4b` vs. `qwen3.5:9b`)."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from src.config import BANAMEX_PALETTE, TELEMETRY_LOG_PATH
from src.observability.telemetry import (
    check_devops_health,
    compare_models_summary,
    load_telemetry_dataframe,
    summarize_telemetry,
    tool_usage_breakdown,
)


def _render_devops_health() -> None:
    """Tarjetas de salud en vivo de Ollama, DuckDB, ChromaDB y SQLite."""
    with st.container(border=True):
        h_l, h_r = st.columns([3, 1], vertical_alignment="center")
        with h_l:
            st.markdown("#### :material/monitor_heart: Salud de Conexiones Locales (DevOps)")
            st.caption("Estado en tiempo real de los motores locales sin salida a internet.")
        with h_r:
            if st.button(
                "Verificar conexiones",
                icon=":material/refresh:",
                width="stretch",
                key="btn_refresh_health",
            ):
                st.rerun()

        health = check_devops_health(timeout_s=2.0)
        c1, c2, c3, c4 = st.columns(4, gap="small")

        ol = health["ollama"]
        with c1:
            with st.container(border=True):
                st.markdown("**:material/neurology: Ollama LLM**")
                if ol["ok"]:
                    st.badge(f"En línea · {ol['latency_ms']} ms", color="green")
                    modelos_txt = ", ".join(ol["models"][:4]) or "sin modelos"
                    st.caption(f"Modelos: {modelos_txt}")
                else:
                    st.badge("Fuera de línea", color="red")
                    st.caption(ol["error"] or f"Sin respuesta en {ol['url']}")

        db = health["duckdb"]
        with c2:
            with st.container(border=True):
                st.markdown("**:material/database: DuckDB (read_only)**")
                if db["ok"]:
                    st.badge(f"OK · {db['latency_ms']} ms", color="green")
                    st.caption(f"{db['rows']:,} filas · {db['size_mb']} MB")
                else:
                    st.badge("No disponible", color="red")
                    st.caption(db["error"])

        ch = health["chromadb"]
        with c3:
            with st.container(border=True):
                st.markdown("**:material/policy: ChromaDB (RAG)**")
                st.badge(
                    "Listo" if ch["ok"] else "Sin inicializar",
                    color="green" if ch["ok"] else "orange",
                )
                st.caption(f"Tamaño en disco: {ch['size_mb']} MB")

        sq = health["sqlite"]
        lg = health["telemetry_log"]
        with c4:
            with st.container(border=True):
                st.markdown("**:material/storage: Estado y Log**")
                st.badge("Activo" if sq["ok"] else "Nuevo", color="blue")
                st.caption(f"Checkpoints: {sq['size_mb']} MB · Log: {lg['size_mb']} MB")


def _plot_tokens_by_model(comp_df) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Tokens Entrada (prom)",
            x=comp_df["Modelo"],
            y=comp_df["Tokens Entrada (prom)"],
            marker_color=BANAMEX_PALETTE["navy"],
        )
    )
    fig.add_trace(
        go.Bar(
            name="Tokens Salida (prom)",
            x=comp_df["Modelo"],
            y=comp_df["Tokens Salida (prom)"],
            marker_color=BANAMEX_PALETTE["crimson"],
        )
    )
    fig.update_layout(
        title="Consumo Promedio de Tokens por Modelo (Entrada vs. Salida)",
        barmode="stack",
        xaxis_title="Modelo",
        yaxis_title="Tokens",
        height=340,
        margin={"l": 40, "r": 20, "t": 50, "b": 40},
        legend={"orientation": "h", "y": -0.2},
    )
    return fig


def _plot_latency_vs_tokens(df) -> go.Figure:
    fig = go.Figure()
    colors = [
        BANAMEX_PALETTE["navy"],
        BANAMEX_PALETTE["crimson"],
        BANAMEX_PALETTE["teal"],
        BANAMEX_PALETTE["amber"],
    ]
    for idx, (model_name, grp) in enumerate(df.groupby("model")):
        label = str(model_name) or "sin_modelo"
        fig.add_trace(
            go.Scatter(
                x=grp["completion_tokens"],
                y=grp["total_latency_s"],
                mode="markers",
                name=label,
                marker={"size": 10, "color": colors[idx % len(colors)], "opacity": 0.85},
                text=grp["route"],
                hovertemplate=(
                    "<b>%{text}</b><br>Tokens salida: %{x}<br>Latencia: %{y:.2f} s<extra></extra>"
                ),
            )
        )
    fig.update_layout(
        title="Latencia Total vs. Tokens Generados por Modelo",
        xaxis_title="Tokens generados",
        yaxis_title="Latencia (s)",
        height=340,
        margin={"l": 40, "r": 20, "t": 50, "b": 40},
        legend={"orientation": "h", "y": -0.2},
    )
    return fig


def render_observabilidad() -> None:
    """Dashboard global de observabilidad ML, DevOps y análisis de tokens."""
    st.markdown("## :material/monitoring: Métricas ML, DevOps y Análisis de Tokens")
    st.caption(
        "Telemetría local persistida en `data/state/telemetry.jsonl` para validar calidad del "
        "agente, consumo de tokens (`qwen3.5:4b` vs. `qwen3.5:9b`), latencias y transferencia."
    )

    _render_devops_health()

    df_all = load_telemetry_dataframe()
    if df_all.empty:
        st.info(
            "Aún no hay eventos registrados en `data/state/telemetry.jsonl`. "
            "Haz algunas preguntas en el **Chat**, genera un **Dictamen**, o corre "
            "`uv run python -m tests.benchmark_tokens --modelos qwen3.5:4b qwen3.5:9b` "
            "para poblar este tablero con datos reales.",
            icon=":material/info:",
        )
        return

    # Filtros globales opcionales (por modelo, ruta y caso)
    with st.container(border=True):
        f1, f2, f3 = st.columns(3)
        models_avail = sorted(m for m in df_all["model"].dropna().unique() if str(m).strip())
        routes_avail = sorted(r for r in df_all["route"].dropna().unique() if str(r).strip())
        cases_avail = sorted(c for c in df_all["case_id"].dropna().unique() if str(c).strip())
        with f1:
            sel_models = st.multiselect(
                "Filtrar por modelo", options=models_avail, default=models_avail
            )
        with f2:
            sel_routes = st.multiselect(
                "Filtrar por ruta", options=routes_avail, default=routes_avail
            )
        with f3:
            sel_case = st.selectbox(
                "Filtrar por caso (opcional)", options=["Todos", *cases_avail], index=0
            )

    df = df_all.copy()
    if sel_models:
        df = df[df["model"].isin(sel_models)]
    if sel_routes:
        df = df[df["route"].isin(sel_routes)]
    if sel_case != "Todos":
        df = df[df["case_id"] == sel_case]

    summary = summarize_telemetry(df)

    # KPIs principales (ML + DevOps)
    k1, k2, k3, k4 = st.columns(4, gap="small")
    k1.metric(
        "Tokens Totales",
        f"{summary['total_tokens']:,}",
        delta=f"In: {summary['prompt_tokens']:,} · Out: {summary['completion_tokens']:,}",
        delta_color="off",
        border=True,
    )
    k2.metric(
        "Velocidad Promedio",
        f"{summary['avg_tokens_per_sec']:.1f} tok/s",
        delta=f"Pico contexto: {summary['max_ctx_usage_pct']}%",
        delta_color="off",
        border=True,
    )
    k3.metric(
        "Latencia p50 / p95",
        f"{summary['latency_p50_s']} s",
        delta=f"p95: {summary['latency_p95_s']} s · Éxito: {summary['success_rate_pct']}%",
        delta_color="off",
        border=True,
    )
    k4.metric(
        "Transferencia y Guardrails",
        f"{summary['transfer_total_kb']:.1f} KB",
        delta=(
            f"Guardrail OK: {summary['guardrail_pass_rate_pct']}% · "
            f"SQL: {summary['db_queries_total']}"
        ),
        delta_color="off",
        border=True,
    )

    tab_tokens, tab_ml, tab_log = st.tabs(
        [
            ":material/token: Análisis de Tokens (4b vs 9b)",
            ":material/verified_user: ML, Tools y Guardrails",
            ":material/receipt_long: Explorador de Log",
        ]
    )

    with tab_tokens:
        comp_df = compare_models_summary(df)
        if not comp_df.empty:
            st.markdown("#### Comparativa por Modelo")
            st.dataframe(comp_df, hide_index=True, width="stretch")
            g1, g2 = st.columns(2, gap="medium")
            with g1:
                st.plotly_chart(_plot_tokens_by_model(comp_df), width="stretch")
            with g2:
                st.plotly_chart(_plot_latency_vs_tokens(df), width="stretch")
        else:
            st.info("No hay suficientes eventos con modelo registrado para comparar.")

    with tab_ml:
        c_left, c_right = st.columns(2, gap="medium")
        with c_left:
            st.markdown("#### Uso de Herramientas (Tools)")
            tools_df = tool_usage_breakdown(df)
            if not tools_df.empty:
                fig_t = go.Figure(
                    go.Bar(
                        x=tools_df["Invocaciones"],
                        y=tools_df["Tool"],
                        orientation="h",
                        marker_color=BANAMEX_PALETTE["navy"],
                    )
                )
                fig_t.update_layout(
                    height=320,
                    margin={"l": 20, "r": 20, "t": 20, "b": 30},
                    yaxis={"autorange": "reversed"},
                )
                st.plotly_chart(fig_t, width="stretch")
            else:
                st.caption("Aún no se han invocado herramientas en los eventos filtrados.")
        with c_right:
            st.markdown("#### Resumen de Confiabilidad y Transferencia")
            st.metric(
                "Guardrail sin alertas",
                f"{summary['guardrail_pass_rate_pct']}%",
                delta=f"Errores de tool: {summary['tool_error_rate_pct']}%",
                delta_color="off",
                border=True,
            )
            st.metric(
                "Datos transferidos (Entrada / Salida)",
                f"{summary['transfer_in_kb']:.1f} KB / {summary['transfer_out_kb']:.1f} KB",
                delta=f"Filas devueltas por DuckDB: {summary['db_rows_total']:,}",
                delta_color="off",
                border=True,
            )

    with tab_log:
        cols_show = [
            c
            for c in (
                "timestamp",
                "source",
                "route",
                "model",
                "status",
                "prompt_tokens",
                "completion_tokens",
                "tokens_per_sec",
                "total_latency_s",
                "turns",
                "tool_errors",
                "guardrail_passed",
                "payload_out_bytes",
            )
            if c in df.columns
        ]
        st.dataframe(df[cols_show].iloc[::-1], hide_index=True, width="stretch")
        d1, d2 = st.columns(2)
        with d1:
            st.download_button(
                "Descargar log filtrado (.csv)",
                data=df[cols_show].to_csv(index=False).encode("utf-8-sig"),
                file_name="bankagent_telemetry.csv",
                mime="text/csv",
                icon=":material/download:",
                width="stretch",
            )
        with d2:
            if TELEMETRY_LOG_PATH.exists():
                st.download_button(
                    "Descargar log completo (.jsonl)",
                    data=TELEMETRY_LOG_PATH.read_bytes(),
                    file_name="telemetry.jsonl",
                    mime="application/x-ndjson",
                    icon=":material/data_object:",
                    width="stretch",
                )
