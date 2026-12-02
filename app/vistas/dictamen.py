"""Dictamen ejecutivo con Human-in-the-Loop y auditoria SQL y telemetria."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import streamlit as st

from app.constantes import CHART_LABELS
from app.estado import resolve_active_contract
from src.agent.graph import build_agent_graph, make_initial_state
from src.config import (
    MAX_NCL_RATE_PCT,
    MAX_OVER30_RATE_PCT,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
    OLLAMA_NUM_CTX,
)
from src.observability.telemetry import TelemetryEvent, log_graph_run, log_telemetry_event
from src.skills.git_governance import (
    commit_ai_draft,
    commit_human_approval,
    get_case_diff,
    save_case_artifacts,
)
from src.skills.report_tools import compilar_entregables_ejecutivos
from src.skills.viz_tools import ChartType, generar_grafica_portafolio


def _run_agent_for_case(case: dict[str, Any]) -> None:
    prompt = (
        f"Analiza el segmento CHANNEL='{case['channel']}', AGE_TAG='{case['age_tag']}', "
        f"SCORE_TAG='{case['score_tag']}'. Obtén su resumen de portafolio, revisa su curva de "
        "maduración, consulta el manual de apetito de riesgo y redacta un dictamen ejecutivo "
        "con recomendación concreta (Expandir, Restringir Línea o Suspender Originación)."
    )
    active_prompt, active_tools, _ = resolve_active_contract()
    graph = build_agent_graph(with_interrupt=True)
    config = {"configurable": {"thread_id": f"case-{case['case_id']}"}}
    t0 = time.perf_counter()
    try:
        result = graph.invoke(
            make_initial_state(
                prompt=prompt,
                case_id=case["case_id"],
                system_prompt=active_prompt,
                allowed_tools=active_tools,
            ),
            config=config,
        )
    except Exception as exc:  # noqa: BLE001
        log_telemetry_event(
            TelemetryEvent(
                source="dictamen",
                route="dictamen",
                case_id=case["case_id"],
                model=OLLAMA_MODEL,
                status="error",
                error_type=type(exc).__name__,
                total_latency_s=round(time.perf_counter() - t0, 2),
                payload_in_bytes=len(prompt.encode("utf-8")),
            )
        )
        st.error(
            f"No se pudo generar el dictamen con Ollama (`{OLLAMA_MODEL}` en "
            f"`{OLLAMA_BASE_URL}`): `{exc}`. Verifica que Ollama esté encendido "
            "y que el modelo esté descargado.",
            icon=":material/error:",
        )
        return
    log_graph_run(
        result,
        source="dictamen",
        route="dictamen",
        case_id=case["case_id"],
        prompt_text=prompt,
        total_latency_s=time.perf_counter() - t0,
    )

    draft = result.get("draft_dictamen", "")
    queries = result.get("sql_queries", [])
    evidence = result.get("evidence", [])
    issues = result.get("guardrail_issues", [])

    st.session_state["draft_dictamen"] = draft
    st.session_state["sql_queries"] = queries
    st.session_state["evidence"] = evidence
    st.session_state["guardrail_issues"] = issues
    st.session_state["token_usage"] = result.get("token_usage", {})

    parsed_ev = []
    for item in evidence:
        try:
            parsed_ev.append(json.loads(item) if isinstance(item, str) else item)
        except json.JSONDecodeError:
            parsed_ev.append({"raw": str(item)})

    save_case_artifacts(case["case_id"], queries, parsed_ev, draft)
    try:
        commit_ai_draft(case["case_id"], OLLAMA_MODEL)
    except Exception as exc:  # noqa: BLE001
        st.toast(f"Borrador guardado (sin commit Git automático): {exc}", icon=":material/info:")


def render_dictamen(
    case: dict[str, Any],
    resumen: dict[str, Any],
    filtros: dict[str, Any],
    chart_type: ChartType,
) -> None:
    """Pestaña de dictamen con pausa Human-in-the-Loop. Exporta la grafica elegida."""
    ncl_val = float(resumen["ncl_rate_pct"] or 0.0)
    over30_val = float(resumen["over30_rate_pct"] or 0.0)
    roa_val = float(resumen["net_roa_pct"] or 0.0)

    caso_key = st.session_state["selected_case_key"]
    ia_lista = st.session_state.get("borrador_ia_caso") == caso_key

    with st.container(border=True):
        st.markdown("##### Paso 1 · Redactar el borrador")
        act_l, act_r = st.columns([2, 1], vertical_alignment="center")
        with act_l:
            st.caption(
                "La IA consulta la base de datos y las políticas y escribe una primera versión. "
                "Puede tardar un par de minutos. Ese borrador se guarda como versión inicial."
            )
        with act_r:
            if st.button(
                "Redactar borrador con IA",
                icon=":material/smart_toy:",
                type="secondary" if ia_lista else "primary",
                use_container_width=True,
            ):
                with st.spinner(f"Consultando DuckDB, RAG y `{OLLAMA_MODEL}`..."):
                    try:
                        _run_agent_for_case(case)
                        ia_lista = True
                        st.session_state["borrador_ia_caso"] = caso_key
                        st.session_state["borrador_ia_texto"] = st.session_state["draft_dictamen"]
                        st.toast(
                            "Borrador IA listo para revisión.",
                            icon=":material/check_circle:",
                        )
                    except Exception as exc:  # noqa: BLE001
                        st.error(
                            f"Error al ejecutar Ollama/LangGraph: {exc}. "
                            "Verifica que Ollama esté abierto en `http://localhost:11434`."
                        )
        if ia_lista:
            st.caption(":material/check_circle: Borrador de IA listo, revísalo en el paso 2.")

    with st.container(border=True):
        st.markdown("##### Paso 2 · Revisar y editar")
        if ia_lista:
            st.caption(
                "Este es el borrador redactado por la IA y es el que se incluirá en el reporte. "
                "Revísalo y ajústalo a tu criterio, con un tono formal y claro. "
                "Si vuelves a redactar con IA, se reemplaza el texto actual."
            )
        else:
            st.caption(
                "Este texto es el que se incluirá en el reporte. Puedes ajustarlo a tu criterio, "
                "con un tono formal y claro. Si prefieres partir de una propuesta, "
                "redáctala con IA en el paso 1."
            )
        if st.session_state["guardrail_issues"]:
            st.warning(
                "El verificador encontró cifras que no vienen de la base de datos: "
                + ", ".join(st.session_state["guardrail_issues"]),
                icon=":material/warning:",
            )

        default_draft = st.session_state["draft_dictamen"] or (
            f"Segmento {case['channel']} | {case['age_tag']} | {case['score_tag']}.\n"
            f"- Cuentas iniciales (MOB 0): {resumen['cuentas_iniciales_mob0']:,}\n"
            f"- Pérdida Neta (NCL/ENR): {resumen['ncl_rate_pct']}%\n"
            f"- Morosidad Over30 (Over30/ENR): {resumen['over30_rate_pct']}%\n"
            f"- Utilidad Neta acumulada: ${resumen['utilidad_neta']:,.2f}\n\n"
            "Dictamen preliminar: presiona 'Redactar borrador con IA' o edita este texto."
        )
        edited_draft = st.text_area(
            "Texto del dictamen (editable)",
            value=default_draft,
            height=260,
            label_visibility="collapsed",
        )
        st.session_state["draft_dictamen"] = edited_draft

    with st.container(border=True):
        st.markdown("##### Paso 3 · Aprobar y descargar")
        st.caption(
            f"Gráfica que se incluye en el reporte: **{CHART_LABELS[chart_type]}** "
            "(se cambia en la página Gráficas). Al aprobar se generan el Word, la presentación "
            "y el PDF, y tu versión final se guarda en Git."
        )
        with st.container():
            if st.button(
                "Aprobar y generar reporte",
                icon=":material/verified:",
                type="primary" if ia_lista else "secondary",
                use_container_width=True,
            ):
                with st.spinner("Exportando PNG, compilando DOCX/PPTX y commiteando en Git..."):
                    viz_res = json.loads(
                        generar_grafica_portafolio.invoke(
                            {
                                "tipo_grafica": chart_type,
                                "case_id": case["case_id"],
                                "filtros": filtros,
                                "export_png": True,
                            }
                        )
                    )["data"]
                    estado_riesgo = (
                        "FUERA DE APETITO"
                        if ncl_val > MAX_NCL_RATE_PCT or over30_val > MAX_OVER30_RATE_PCT
                        else ("VIGILANCIA" if ncl_val >= 12.0 else "EN APETITO")
                    )
                    lineas_m = resumen["lineas_credito_iniciales_mob0"] / 1e6
                    util_m = resumen["utilidad_neta"] / 1e6
                    ncl_delta = ncl_val - MAX_NCL_RATE_PCT
                    over30_delta = over30_val - MAX_OVER30_RATE_PCT
                    kpis_payload = [
                        {
                            "label": "Cuentas Iniciales (MOB 0)",
                            "value": f"{resumen['cuentas_iniciales_mob0']:,}",
                            "delta": f"Líneas: ${lineas_m:,.1f}M",
                            "status": "blue",
                        },
                        {
                            "label": "Severidad NCL / ENR",
                            "value": f"{ncl_val:.2f}%",
                            "delta": f"{ncl_delta:+.2f} pp vs límite {MAX_NCL_RATE_PCT}%",
                            "status": "red" if ncl_val > MAX_NCL_RATE_PCT else "green",
                        },
                        {
                            "label": "Morosidad Over30 / ENR",
                            "value": f"{over30_val:.2f}%",
                            "delta": (f"{over30_delta:+.2f} pp vs límite {MAX_OVER30_RATE_PCT}%"),
                            "status": ("red" if over30_val > MAX_OVER30_RATE_PCT else "green"),
                        },
                        {
                            "label": "Utilidad Neta Acumulada",
                            "value": f"${util_m:,.2f}M",
                            "delta": f"ROA Neto: {roa_val:.2f}%",
                            "status": "green" if roa_val >= 0 else "orange",
                        },
                    ]
                    tabla_payload = [
                        [
                            "Ingresos acumulados (REVENUE)",
                            f"${resumen['ingresos_acumulados']:,.2f}",
                            "Cubo DuckDB",
                        ],
                        [
                            "Pérdida bruta (GCLAMTS)",
                            f"${resumen['perdida_bruta_gcl']:,.2f}",
                            "Antes de cobranza",
                        ],
                        [
                            "Recuperación cobranza",
                            f"${resumen['recuperacion_cobranza']:,.2f}",
                            f"Eficiencia: {resumen['recovery_rate_pct']}% (mín 40%)",
                        ],
                        [
                            "Pérdida neta (NCLAMTS)",
                            f"${resumen['perdida_neta_ncl']:,.2f}",
                            f"NCL/ENR: {ncl_val:.2f}% (máx {MAX_NCL_RATE_PCT}%)",
                        ],
                        [
                            "Gastos totales (EXPENSES_TOTAL)",
                            f"${resumen['gastos_totales']:,.2f}",
                            "ACQ + ECM Var/Fix",
                        ],
                        [
                            "Utilidad neta (NET_PROFIT)",
                            f"${resumen['utilidad_neta']:,.2f}",
                            f"ROA Neto: {roa_val:.2f}%",
                        ],
                    ]
                    hallazgos = [
                        (
                            f"Cuentas iniciales (MOB 0): "
                            f"{resumen['cuentas_iniciales_mob0']:,} "
                            f"con líneas por ${lineas_m:,.1f}M."
                        ),
                        (
                            f"Severidad NCL / ENR de {ncl_val:.2f}% "
                            f"({ncl_delta:+.2f} pp vs límite {MAX_NCL_RATE_PCT}%)."
                        ),
                        (
                            f"Morosidad Over30 / ENR de {over30_val:.2f}% "
                            f"(recuperación de cobranza: {resumen['recovery_rate_pct']}%)."
                        ),
                        (f"Utilidad Neta acumulada de ${util_m:,.2f}M (ROA Neto {roa_val:.2f}%)."),
                    ]
                    deck_title = (
                        f"{case['channel']} · {case['age_tag']} · "
                        f"{case['score_tag']} ({estado_riesgo})"
                    )
                    rep_res = json.loads(
                        compilar_entregables_ejecutivos.invoke(
                            {
                                "case_id": case["case_id"],
                                "titulo": deck_title,
                                "hallazgos": hallazgos,
                                "dictamen": edited_draft,
                                "rutas_graficas": [viz_res["ruta_png"]],
                                "estado_riesgo": estado_riesgo,
                                "kpis": kpis_payload,
                                "tabla_metricas": tabla_payload,
                            }
                        )
                    )["data"]
                    save_case_artifacts(
                        case["case_id"],
                        st.session_state["sql_queries"],
                        [{"resumen_cubo": resumen}],
                        edited_draft,
                    )
                    try:
                        git_msg = commit_human_approval(case["case_id"])
                    except Exception as exc:  # noqa: BLE001
                        git_msg = f"Aviso Git: {exc}"
                    st.session_state["last_outputs"] = rep_res
                    st.success(
                        f"Entregables compilados. {git_msg}",
                        icon=":material/check_circle:",
                    )

        last_out = st.session_state.get("last_outputs", {})
        if last_out.get("ruta_docx") and Path(last_out["ruta_docx"]).exists():
            has_pdf = bool(last_out.get("ruta_pdf")) and Path(last_out["ruta_pdf"]).exists()
            st.markdown("**Descargas**")
            cols_dl = st.columns(3 if has_pdf else 2)
            with cols_dl[0]:
                st.download_button(
                    "Descargar Memorándum (.docx)",
                    data=Path(last_out["ruta_docx"]).read_bytes(),
                    file_name=Path(last_out["ruta_docx"]).name,
                    icon=":material/download:",
                    use_container_width=True,
                )
            with cols_dl[1]:
                st.download_button(
                    "Descargar Presentación (.pptx)",
                    data=Path(last_out["ruta_pptx"]).read_bytes(),
                    file_name=Path(last_out["ruta_pptx"]).name,
                    icon=":material/download:",
                    use_container_width=True,
                )
            if has_pdf:
                with cols_dl[2]:
                    st.download_button(
                        "Descargar PDF (.pdf)",
                        data=Path(last_out["ruta_pdf"]).read_bytes(),
                        file_name=Path(last_out["ruta_pdf"]).name,
                        icon=":material/picture_as_pdf:",
                        use_container_width=True,
                    )

        with st.expander(":material/difference: Ver qué cambió respecto al borrador"):
            st.caption("Compara tu versión con el borrador original de la IA, según Git.")
            if st.button("Mostrar cambios", key="ver_cambios"):
                st.session_state["git_diff_text"] = get_case_diff(case["case_id"])
            if st.session_state["git_diff_text"]:
                st.code(st.session_state["git_diff_text"], language="diff")


def render_auditoria() -> None:
    """Pestaña de auditoria: telemetria de contexto y consultas SQL del agente."""
    with st.container(border=True):
        st.markdown("#### :material/speed: Cuánta memoria usó la IA")
        tu = st.session_state.get("token_usage") or {}
        used_ctx = int(tu.get("prompt_eval_count", 0))
        max_ctx = max(int(tu.get("num_ctx", OLLAMA_NUM_CTX)), 1)
        ratio = min(used_ctx / max_ctx, 1.0)
        st.progress(
            ratio,
            text=f"Contexto usado: {used_ctx:,} / {max_ctx:,} tokens ({ratio * 100:.1f}%)",
        )

        t1, t2, t3 = st.columns(3)
        t1.metric("Tokens Generados", f"{tu.get('eval_count', 0):,}", border=True)
        t2.metric("Llamadas al LLM", f"{tu.get('total_calls', 0)}", border=True)
        t3.metric("Última Latencia", f"{tu.get('last_latency_s', 0)} s", border=True)

    with st.container(border=True):
        st.markdown("#### :material/code: Consultas que hizo el agente a la base de datos")
        if st.session_state["sql_queries"]:
            for q in st.session_state["sql_queries"]:
                st.code(q, language="sql")
        else:
            st.caption("Aún no hay consultas en este caso. Aparecen al redactar el borrador.")
