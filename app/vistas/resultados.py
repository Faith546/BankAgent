"""Panel de Resultados: lo que el Copiloto genero en el chat abierto, se muestra junto al chat."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.io as pio
import streamlit as st
import streamlit.components.v1 as components

from app.constantes import PROJECT_ROOT
from src.skills.recuerdame import aprendizaje
from src.skills.report_tools import editar_reporte_chat as editar_reporte
from src.skills.table_tools import markdown_to_dataframe, payload_to_dataframe

# editor del reporte, un componente propio que deja escribir directo en la vista previa
_editor_reporte = components.declare_component(
    "editor_reporte", path=str(PROJECT_ROOT / "src" / "skills" / "reporte" / "editor")
)


def render_panel_resultados() -> None:
    """Panel de resultados: muestra uno a la vez, el mas nuevo primero en el selector."""
    chat_res = st.session_state["chat_activo"]
    resultados = chat_res.get("resultados", [])
    if not resultados:
        st.info(
            "Todavía no has generado resultados. Cuando el agente cree una gráfica, "
            "una tabla o un reporte, aparecerá aquí.",
            icon=":material/inventory_2:",
        )
        return

    # el selector se recuerda aparte porque Streamlit lo borra al cambiar de pagina
    llave_sel = f"panel_sel_{chat_res['id']}"
    indices = list(range(len(resultados) - 1, -1, -1))
    actual = st.session_state.get(llave_sel, len(resultados) - 1)
    if actual not in indices:
        actual = len(resultados) - 1
    k = st.selectbox(
        "Resultado",
        options=indices,
        index=indices.index(actual),
        format_func=lambda i: f"{resultados[i]['titulo']} · {resultados[i].get('fecha', '')}",
        label_visibility="collapsed",
    )
    st.session_state[llave_sel] = k
    r = resultados[k]
    with st.container(border=True):
        icono = {
            "grafica": "bar_chart",
            "reporte": "description",
            "tabla": "table_chart",
        }.get(r["tipo"], "inventory_2")
        st.markdown(f"#### :material/{icono}: {r['titulo']}")
        st.caption(r.get("fecha", ""))

        if r["tipo"] == "grafica":
            for j, figura_json in enumerate(r["figuras"]):
                fig_res = pio.from_json(figura_json)
                fig_res.update_layout(width=None, height=420)
                st.plotly_chart(
                    fig_res,
                    use_container_width=True,
                    key=f"res_graf_{chat_res['id']}_{k}_{j}",
                )
            if r.get("tabla"):
                st.dataframe(
                    pd.DataFrame(r["tabla"]["filas"], columns=r["tabla"]["encabezado"]),
                    hide_index=True,
                    use_container_width=True,
                )
            if r.get("texto"):
                st.markdown(r["texto"])

        elif r["tipo"] == "tabla":
            dfs = r.get("dataframes") or []
            if dfs:
                for idx_df, payload_df in enumerate(dfs):
                    df_tab = payload_to_dataframe(payload_df)
                    if payload_df.get("titulo"):
                        st.caption(payload_df["titulo"])
                    st.dataframe(df_tab, hide_index=True, width="stretch")
                    st.download_button(
                        "Descargar CSV",
                        data=df_tab.to_csv(index=False).encode("utf-8-sig"),
                        file_name=f"tabla_{chat_res['id']}_{k}_{idx_df}.csv",
                        mime="text/csv",
                        icon=":material/download:",
                        key=f"res_csv_{chat_res['id']}_{k}_{idx_df}",
                        on_click=aprendizaje.dar_recompensa,
                        args=(chat_res["id"], 1),
                    )
            else:
                for idx_t, t in enumerate(r.get("tablas", [])):
                    df_md = markdown_to_dataframe(t)
                    if df_md is not None:
                        st.dataframe(df_md, hide_index=True, width="stretch")
                        st.download_button(
                            "Descargar CSV",
                            data=df_md.to_csv(index=False).encode("utf-8-sig"),
                            file_name=f"tabla_{chat_res['id']}_{k}_{idx_t}.csv",
                            mime="text/csv",
                            icon=":material/download:",
                            key=f"res_csv_md_{chat_res['id']}_{k}_{idx_t}",
                            on_click=aprendizaje.dar_recompensa,
                            args=(chat_res["id"], 1),
                        )
                    else:
                        st.markdown(t)

        elif r["tipo"] == "reporte":
            ruta_docx = Path(r["docx"])
            ruta_html = Path(r["html"]) if r.get("html") else None
            ruta_pdf = ruta_docx.with_suffix(".pdf")
            llave = f"editor_{chat_res['id']}_{k}"
            # vista previa editable, se da clic en el texto, se escribe y se guarda
            if ruta_html and ruta_html.exists() and ruta_docx.with_suffix(".json").exists():
                guardado = _editor_reporte(
                    html=ruta_html.read_text(encoding="utf-8"),
                    guardado=st.session_state.get(f"guardado_{llave}", False),
                    key=llave,
                    default=None,
                )
                if guardado and guardado.get("nonce") != st.session_state.get(f"nonce_{llave}"):
                    st.session_state[f"nonce_{llave}"] = guardado["nonce"]
                    try:
                        avisos = editar_reporte(ruta_docx, guardado["cambios"])
                        st.session_state[f"guardado_{llave}"] = True
                        st.session_state[f"avisos_{llave}"] = avisos
                    except Exception as exc:  # noqa: BLE001
                        st.session_state[f"avisos_{llave}"] = []
                        st.error(f"No se pudieron guardar los cambios. {exc}")
                    st.rerun()
                # Si hay cifras fuera del cubo se avisa, pero se respeta la edicion
                if st.session_state.get(f"avisos_{llave}"):
                    st.warning(
                        "Estas cifras no salen del cubo, "
                        "revísalas antes de mandar el reporte: "
                        + ", ".join(st.session_state[f"avisos_{llave}"]),
                        icon=":material/warning:",
                    )
            elif ruta_html and ruta_html.exists():
                # reportes viejos sin piezas guardadas solo se pueden ver
                components.html(ruta_html.read_text(encoding="utf-8"), height=750, scrolling=True)
            else:
                st.caption("No hay vista previa para este reporte, pero puedes descargar el Word.")
            ruta_pptx = ruta_docx.with_suffix(".pptx")
            d1, d2, d3 = st.columns(3)
            with d1:
                if ruta_docx.exists():
                    # si lo descarga es recompensa para el agente
                    st.download_button(
                        "Descargar Word (.docx)",
                        data=ruta_docx.read_bytes(),
                        file_name=ruta_docx.name,
                        icon=":material/download:",
                        use_container_width=True,
                        key=f"res_docx_{chat_res['id']}_{k}",
                        on_click=aprendizaje.dar_recompensa,
                        args=(chat_res["id"], 1),
                    )
            with d2:
                if ruta_pdf.exists():
                    st.download_button(
                        "Descargar PDF",
                        data=ruta_pdf.read_bytes(),
                        file_name=ruta_pdf.name,
                        icon=":material/picture_as_pdf:",
                        use_container_width=True,
                        key=f"res_pdf_{chat_res['id']}_{k}",
                        on_click=aprendizaje.dar_recompensa,
                        args=(chat_res["id"], 1),
                    )
            with d3:
                if ruta_pptx.exists():
                    st.download_button(
                        "Descargar PPTX (16:9)",
                        data=ruta_pptx.read_bytes(),
                        file_name=ruta_pptx.name,
                        icon=":material/slideshow:",
                        use_container_width=True,
                        key=f"res_pptx_{chat_res['id']}_{k}",
                        on_click=aprendizaje.dar_recompensa,
                        args=(chat_res["id"], 1),
                    )
