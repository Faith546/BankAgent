"""Pruebas unitarias offline para tablas deterministas con Pandas DataFrame."""

from __future__ import annotations

import pyarrow as pa
from langchain_core.messages import ToolMessage

from src.skills.contracts import ok
from src.skills.table_tools import (
    extraer_tablas_desde_tools,
    markdown_to_dataframe,
    payload_to_dataframe,
    solicita_tabla,
)


def test_solicita_tabla_detects_explicit_requests() -> None:
    assert solicita_tabla("Dame una tabla de pérdida neta por canal") is True
    assert solicita_tabla("pásamelo en tabla por favor") is True
    assert solicita_tabla("Hazme un cuadro comparativo de Aeropuerto vs Branch") is True
    assert solicita_tabla("¿Cuál es la pérdida neta de Branch?") is False


def test_markdown_to_dataframe_parses_valid_table() -> None:
    md = "| Canal | NCL % | Cuentas |\n| :--- | ---: | ---: |\n| Branch | 9.53 | 173047 |\n"
    df = markdown_to_dataframe(md)
    assert df is not None
    assert list(df.columns) == ["Canal", "NCL %", "Cuentas"]
    assert len(df) == 1
    assert df.iloc[0]["Canal"] == "Branch"
    assert markdown_to_dataframe("texto sin tabla") is None


def test_extraer_tablas_desde_tools_builds_pandas_dataframes() -> None:
    msg_sql = ToolMessage(
        tool_call_id="t1",
        name="ejecutar_sql_select_seguro",
        content=ok(
            {
                "proposito": "Comparativa de pérdida neta por canal",
                "total_filas": 2,
                "datos": [
                    {"CHANNEL": "Costco", "ncl_rate_pct": 10.4},
                    {"CHANNEL": "Branch", "ncl_rate_pct": 9.53},
                ],
                "sql_ejecutado": "SELECT ...",
            }
        ),
    )
    msg_kpi = ToolMessage(
        tool_call_id="t2",
        name="obtener_resumen_portafolio",
        content=ok(
            {
                "canal": "Aeropuerto",
                "cuentas_iniciales_mob0": 28152,
                "ncl_rate_pct": 8.56,
                "sql_ejecutado": "SELECT ...",
            }
        ),
    )
    tablas = extraer_tablas_desde_tools([msg_sql, msg_kpi])
    assert len(tablas) == 2

    df_sql = payload_to_dataframe(tablas[0])
    assert list(df_sql.columns) == ["CHANNEL", "ncl_rate_pct"]
    assert len(df_sql) == 2
    assert pa.Table.from_pandas(df_sql) is not None

    df_kpi = payload_to_dataframe(tablas[1])
    assert list(df_kpi.columns) == ["Métrica", "Valor"]
    assert "sql_ejecutado" not in df_kpi["Métrica"].tolist()
    # Columna Valor mezcla str ('Aeropuerto'), int (28152) y float (8.56): debe serializar a Arrow
    assert pa.Table.from_pandas(df_kpi) is not None
