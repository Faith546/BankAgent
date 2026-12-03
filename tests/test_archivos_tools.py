"""Pruebas unitarias offline para consultar_documentos_adjuntos y consultar_reportes_previos."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.agent.graph import TOOL_MAP
from src.skills import archivos_tools
from src.skills.contracts import ErrorCode


def test_archivos_tools_are_registered_in_tool_map() -> None:
    assert "consultar_documentos_adjuntos" in TOOL_MAP
    assert "consultar_reportes_previos" in TOOL_MAP
    assert len(TOOL_MAP) == 12


def test_consultar_documentos_adjuntos_empty_and_filtered() -> None:
    fake_col = MagicMock()
    fake_col.count.return_value = 0
    with patch.object(archivos_tools.rag_dinamico, "obtener_coleccion", return_value=fake_col):
        res_empty = json.loads(
            archivos_tools.consultar_documentos_adjuntos.invoke({"consulta": "NCL Branch"})
        )
    assert res_empty["status"] == "empty"

    fake_col.count.return_value = 2
    fake_col.query.return_value = {
        "documents": [["NCL de Branch fue 14.2%", "Texto irrelevante"]],
        "metadatas": [
            [
                {"nombre": "reporte_q3.pdf", "chat_id": "chat-1", "pedazo": 0},
                {"nombre": "otro.pdf", "chat_id": "chat-1", "pedazo": 1},
            ]
        ],
        "distances": [[0.35, 1.88]],
    }
    with patch.object(archivos_tools.rag_dinamico, "obtener_coleccion", return_value=fake_col):
        res_ok = json.loads(
            archivos_tools.consultar_documentos_adjuntos.invoke(
                {"consulta": "NCL Branch", "chat_id": "chat-1", "top_k": 2}
            )
        )
    assert res_ok["status"] == "ok"
    assert res_ok["data"]["total"] == 1
    assert res_ok["data"]["fragmentos"][0]["documento"] == "reporte_q3.pdf"
    assert fake_col.query.call_args.kwargs["where"] == {"chat_id": "chat-1"}


def test_consultar_reportes_previos_lists_reads_and_blocks_traversal(tmp_path: Path) -> None:
    cases_dir = tmp_path / "cases"
    outputs_dir = tmp_path / "outputs"
    reportes_dir = outputs_dir / "reportes"
    case_1 = cases_dir / "CASO-2026-0001"
    case_1.mkdir(parents=True)
    reportes_dir.mkdir(parents=True)
    (case_1 / "draft_dictamen.md").write_text(
        "# Dictamen\nRecomendación: Restringir Línea en Branch.", encoding="utf-8"
    )
    (reportes_dir / "reporte_branch.html").write_text(
        "<html><body><h1>Reporte Branch</h1><p>NCL 13.5%</p></body></html>", encoding="utf-8"
    )

    with (
        patch.object(archivos_tools, "CASES_DIR", cases_dir),
        patch.object(archivos_tools, "OUTPUTS_DIR", outputs_dir),
    ):
        listed = json.loads(archivos_tools.consultar_reportes_previos.invoke({}))
        assert listed["status"] == "ok"
        assert listed["data"]["casos"][0]["case_id"] == "CASO-2026-0001"
        assert listed["data"]["reportes_chat"][0]["nombre"] == "reporte_branch"

        case_res = json.loads(
            archivos_tools.consultar_reportes_previos.invoke({"identificador": "CASO-2026-0001"})
        )
        assert case_res["status"] == "ok"
        assert "Restringir Línea" in case_res["data"]["dictamen"]

        rep_res = json.loads(
            archivos_tools.consultar_reportes_previos.invoke({"identificador": "reporte_branch"})
        )
        assert rep_res["status"] == "ok"
        assert "NCL 13.5%" in rep_res["data"]["contenido"]

        traversal = json.loads(
            archivos_tools.consultar_reportes_previos.invoke({"identificador": "../secret"})
        )
        assert traversal["status"] == "error"
        assert traversal["error"]["code"] == ErrorCode.SANDBOX_VIOLATION.value

        missing = json.loads(
            archivos_tools.consultar_reportes_previos.invoke({"identificador": "CASO-9999"})
        )
        assert missing["status"] == "empty"
        assert "CASO-2026-0001" in missing["error"]["disponibles"]
