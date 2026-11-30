"""Pestaña de Contratos de Agente: generación, validación y aprobación HITL (Issue 10)."""

from __future__ import annotations

import json

import streamlit as st

from app.constantes import DOMAIN_CATEGORY_LABELS, TOOL_FRIENDLY_LABELS
from src.config import OLLAMA_MODELOS
from src.skills.prompt_contract_generator import (
    REGISTERED_TOOL_NAMES,
    generate_prompt_contract_draft,
    get_valid_cube_variables,
    list_approved_prompt_contracts,
    load_approved_prompt_contract,
    save_approved_prompt_contract,
)


def _format_generation_mode(mode: str) -> tuple[str, str]:
    """Convierte el modo técnico de generación en etiqueta legible y color de badge."""
    raw = (mode or "deterministic").strip()
    if raw.startswith("ollama:"):
        model_name = raw.split(":", 1)[1]
        return f"Generado con Ollama ({model_name})", "blue"
    if raw == "deterministic_fallback":
        return "Modo determinista (respaldo sin Ollama)", "orange"
    return "Modo determinista", "violet"


def render_contratos() -> None:
    """Renderiza el generador de perfiles bancarios, revisión HITL y catálogo aprobado."""
    with st.container(border=True):
        st.markdown("#### :material/contract: Generador de Perfiles de Agente")
        st.caption(
            "Crea perfiles especializados del asistente (ej. Presentador Ejecutivo, "
            "Cobranza, Rentabilidad o Auditoría de Comité) restringidos al dominio "
            "bancario y a las reglas de seguridad de Banamex. Todo borrador requiere "
            "aprobación humana antes de activarse."
        )
        with st.form("form_generar_contrato"):
            solicitud_contrato = st.text_area(
                "Describe qué tipo de perfil bancario necesitas",
                placeholder=(
                    "Ej. Agente especializado en presentaciones para Top Management "
                    "que resuma gráficas y hallazgos financieros con claridad."
                ),
                height=100,
            )
            c_cap, c_llm = st.columns([2, 1], vertical_alignment="bottom")
            with c_cap:
                tools_sel = st.multiselect(
                    "Capacidades habilitadas (opcional; vacío = selección automática)",
                    options=list(REGISTERED_TOOL_NAMES),
                    default=[],
                    format_func=lambda t: TOOL_FRIENDLY_LABELS.get(t, t),
                )
            with c_llm:
                use_ollama_contract = st.toggle(
                    "Redactar con Ollama local",
                    value=False,
                    help=(
                        "Encendido: redacta el borrador con el modelo local de Ollama. "
                        "Apagado: genera un borrador determinista instantáneo."
                    ),
                )
            with st.expander("Opciones avanzadas (opcional)"):
                custom_contract_id = st.text_input(
                    "Identificador interno opcional",
                    placeholder="Ej. agente_presentador",
                )
                vars_sel = st.multiselect(
                    "Variables específicas del cubo (opcional)",
                    options=list(get_valid_cube_variables()),
                    default=[],
                )
            submitted_contract = st.form_submit_button(
                "Generar borrador y validar seguridad",
                icon=":material/auto_awesome:",
                type="primary",
                width="stretch",
            )

        if submitted_contract:
            if not solicitud_contrato.strip():
                st.warning(
                    "Escribe primero el objetivo bancario del perfil.",
                    icon=":material/warning:",
                )
            else:
                modelo_actual = OLLAMA_MODELOS[st.session_state.get("modelo_elegido") or "Normal"]
                with st.spinner("Validando dominio bancario y reglas de seguridad..."):
                    raw_res = generate_prompt_contract_draft(
                        solicitud=solicitud_contrato.strip(),
                        contract_id=custom_contract_id.strip() or None,
                        allowed_tools=tools_sel or None,
                        focus_variables=vars_sel or None,
                        use_llm=use_ollama_contract,
                        modelo=modelo_actual,
                    )
                parsed_res = json.loads(raw_res)
                if parsed_res.get("status") == "ok":
                    st.session_state["contract_draft_result"] = parsed_res["data"]
                    gen_mode = parsed_res["data"].get("generation_mode", "deterministic")
                    if gen_mode == "deterministic_fallback":
                        st.warning(
                            "No se pudo conectar con Ollama local; se generó un borrador "
                            "en modo determinista de respaldo.",
                            icon=":material/warning:",
                        )
                    else:
                        st.success(
                            "Borrador validado y listo para revisión humana.",
                            icon=":material/check_circle:",
                        )
                else:
                    err_info = parsed_res.get("error") or {}
                    st.session_state["contract_draft_result"] = None
                    st.error(
                        err_info.get("message", "Solicitud rechazada."),
                        icon=":material/gpp_bad:",
                    )

    draft_data = st.session_state.get("contract_draft_result")
    if draft_data:
        with st.container(border=True):
            contract_obj = draft_data["contract"]
            gen_mode = draft_data.get("generation_mode", "deterministic")
            mode_label, mode_color = _format_generation_mode(gen_mode)
            cat_label = DOMAIN_CATEGORY_LABELS.get(
                contract_obj["domain_category"], contract_obj["domain_category"]
            )
            est_tok = int(draft_data.get("estimated_tokens", 0))
            max_tok = max(int(draft_data.get("max_tokens_budget", 1800)), 1)

            st.markdown(
                f"#### :material/fact_check: Revisión previa — {contract_obj['agent_name_es']}"
            )
            with st.container(horizontal=True):
                st.badge(mode_label, icon=":material/smart_toy:", color=mode_color)
                st.badge(cat_label, icon=":material/category:", color="gray")
                st.badge("Pendiente de aprobación", icon=":material/pending:", color="orange")

            cap_names = [
                TOOL_FRIENDLY_LABELS.get(t, t) for t in contract_obj.get("allowed_tools", [])
            ]
            st.markdown(
                f"**Capacidades autorizadas:** {', '.join(cap_names)}  \n"
                f"**Estructura de salida:** "
                f"{' · '.join(contract_obj['output_contract']['sections'])}"
            )
            st.progress(
                min(est_tok / max_tok, 1.0),
                text=f"Tamaño del perfil: {est_tok:,} / {max_tok:,} tokens estimados",
            )
            with st.expander("Detalle técnico (Prompt Contract y JSON)", expanded=False):
                st.code(draft_data["prompt_markdown"], language="markdown")
                st.json(contract_obj)

            col_rev, col_ok, col_disc = st.columns([2, 1.2, 0.8], vertical_alignment="bottom")
            with col_rev:
                approver_name = st.text_input(
                    "Aprobado por (nombre o iniciales)",
                    placeholder="Ej. Diego / Comité Riesgos",
                    key="contract_approver_name",
                )
            with col_ok:
                if st.button(
                    "Aprobar y guardar",
                    icon=":material/verified:",
                    type="primary",
                    width="stretch",
                    key="btn_approve_contract",
                ):
                    save_raw = save_approved_prompt_contract(
                        contract_obj,
                        approved_by=approver_name,
                        generation_mode=gen_mode,
                    )
                    save_parsed = json.loads(save_raw)
                    if save_parsed.get("status") == "ok":
                        saved_id = save_parsed["data"]["contract_id"]
                        agent_label = contract_obj["agent_name_es"]
                        st.session_state["active_contract_id"] = saved_id
                        st.session_state["contract_draft_result"] = None
                        st.toast(
                            f"Perfil '{agent_label}' aprobado y activado.",
                            icon=":material/verified:",
                        )
                        st.rerun()
                    else:
                        err_msg = (save_parsed.get("error") or {}).get(
                            "message", "No se pudo guardar el contrato."
                        )
                        st.error(err_msg, icon=":material/error:")
            with col_disc:
                if st.button(
                    "Descartar",
                    icon=":material/close:",
                    width="stretch",
                    key="btn_discard_contract",
                ):
                    st.session_state["contract_draft_result"] = None
                    st.rerun()

    approved_list = list_approved_prompt_contracts()
    with st.container(border=True):
        st.markdown(f"#### :material/verified_user: Perfiles aprobados ({len(approved_list)})")
        if not approved_list:
            st.info(
                "Aún no hay perfiles personalizados aprobados. El agente opera con "
                "el perfil base (Analista General Banamex).",
                icon=":material/info:",
            )
        for item in approved_list:
            cid = item["contract_id"]
            is_active = st.session_state.get("active_contract_id") == cid
            mode_label, mode_color = _format_generation_mode(
                item.get("generation_mode", "deterministic")
            )
            cat_label = DOMAIN_CATEGORY_LABELS.get(
                item["domain_category"], item["domain_category"]
            )
            c_info, c_act = st.columns([3, 1.2], vertical_alignment="center")
            with c_info:
                st.markdown(f"**{item['agent_name_es']}**")
                with st.container(horizontal=True):
                    st.badge(mode_label, icon=":material/smart_toy:", color=mode_color)
                    st.badge(cat_label, color="gray")
                st.caption(f"Aprobado por: {item['approved_by']}")
            with c_act:
                if is_active:
                    st.badge("Activo", icon=":material/check_circle:", color="green")
                elif st.button(
                    "Activar perfil",
                    icon=":material/play_arrow:",
                    key=f"activate_contract_{cid}",
                    width="stretch",
                ):
                    st.session_state["active_contract_id"] = cid
                    st.toast(
                        f"Perfil '{item['agent_name_es']}' activado.",
                        icon=":material/contract:",
                    )
                    st.rerun()
            loaded_item = load_approved_prompt_contract(cid)
            if loaded_item:
                with st.expander("Detalle técnico del perfil"):
                    st.code(loaded_item["prompt_markdown"], language="markdown")
