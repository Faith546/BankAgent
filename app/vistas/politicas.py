"""Pestaña Politicas: manuales que consulta el agente en ChromaDB (familia del chat)."""

from __future__ import annotations

import streamlit as st

from src.skills.interpretacion import politicas


def render_politicas() -> None:
    """Pestaña de politicas: subir, ver y borrar los manuales que consulta el agente."""
    # Subida de manuales que consulta el agente en ChromaDB
    with st.container(border=True):
        st.markdown("#### :material/upload_file: Subir o actualizar una política")
        st.caption(
            "Si el archivo se llama igual que uno que ya existe, lo reemplaza. "
            "El agente usa la versión nueva desde la siguiente pregunta."
        )
        with st.form("form_politica", clear_on_submit=True):
            nuevo_manual = st.file_uploader("Manual de política", type=["md", "pdf", "docx"])
            if st.form_submit_button("Subir política", icon=":material/upload:"):
                if nuevo_manual is None:
                    st.warning("Primero escoge un archivo.")
                else:
                    with st.spinner("Leyendo el manual y guardándolo en ChromaDB..."):
                        try:
                            total = politicas.guardar_politica(
                                nuevo_manual.name, nuevo_manual.getvalue()
                            )
                            st.success(f"{nuevo_manual.name} quedó cargado con {total} secciones.")
                        except Exception as exc:  # noqa: BLE001
                            st.error(f"No se pudo cargar la política. {exc}")

    manuales = politicas.listar_politicas()
    if not manuales:
        st.info(
            "Aquí aparecerán las políticas que consulta el agente.",
            icon=":material/policy:",
        )
    for manual in manuales:
        # cada politica va en su tarjeta como en resultados
        with st.container(border=True):
            st.markdown(f"#### :material/description: {manual['nombre']}")
            estado = (
                f"{manual['secciones']} secciones en ChromaDB"
                if manual["secciones"]
                else "Sin indexar, vuelve a subirlo"
            )
            st.caption(f"{manual['fecha']} · {estado}")
            with st.expander("Ver contenido", icon=":material/visibility:"):
                try:
                    st.markdown(
                        politicas.contenido_politica(manual["nombre"]) or "Sin contenido guardado."
                    )
                except Exception as exc:  # noqa: BLE001
                    st.caption(f"No se pudo leer el contenido. {exc}")
            # el borrado pide confirmacion para no quitar una politica por accidente
            with st.popover("Borrar", icon=":material/delete:"):
                st.write(f"¿Seguro que quieres borrar {manual['nombre']}?")
                if st.button(
                    "Sí, borrar", key=f"borrar_politica_{manual['nombre']}", type="primary"
                ):
                    politicas.borrar_politica(manual["nombre"])
                    st.rerun()
