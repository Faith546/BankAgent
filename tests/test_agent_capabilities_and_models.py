"""Pruebas unitarias offline para modelos dinámicos, ayuda en chat y RAG contextual."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import plotly.graph_objects as go

from app.vistas.chat import (
    _es_followup_interpretacion,
    _es_pregunta_ayuda,
    _resumir_tabla_resultado,
)
from src.config import OLLAMA_MODELOS
from src.observability.telemetry import build_model_catalog, resolve_available_model
from src.skills import rag_tools
from src.skills.interpretacion import politicas
from src.skills.viz_tools import summarize_plotly_figure


def test_build_model_catalog_locks_missing_and_detects_extra_models() -> None:
    installed = [
        "qwen3.5:4b",
        "qwen3.5:9b",
        "llama3.2:8b",
        "nomic-embed-text:latest",
        "qwen2.5vl:7b",
    ]
    catalog = build_model_catalog(OLLAMA_MODELOS, installed, ollama_online=True)
    by_label = {item["label"]: item for item in catalog}

    assert by_label["Rápido"]["installed"] is True
    assert by_label["Normal"]["installed"] is True
    assert by_label["Potente"]["model"] == "qwen3.8:27b"
    assert by_label["Potente"]["installed"] is False
    assert "llama3.2:8b" in by_label
    assert by_label["llama3.2:8b"]["tier"] == "detected"
    assert "nomic-embed-text:latest" not in by_label
    assert "qwen2.5vl:7b" not in by_label


def test_resolve_available_model_falls_back_from_locked_model() -> None:
    catalog = build_model_catalog(OLLAMA_MODELOS, ["qwen3.5:4b", "qwen3.5:9b"], ollama_online=True)
    label, model = resolve_available_model("Potente", catalog)
    assert label == "Normal"
    assert model == "qwen3.5:9b"

    catalog_4b_only = build_model_catalog(OLLAMA_MODELOS, ["qwen3.5:4b"], ollama_online=True)
    label_4b, model_4b = resolve_available_model("Normal", catalog_4b_only)
    assert label_4b == "Rápido"
    assert model_4b == "qwen3.5:4b"


def test_es_pregunta_ayuda_distinguishes_help_from_data_requests() -> None:
    assert _es_pregunta_ayuda("que puedes hacer?") is True
    assert (
        _es_pregunta_ayuda("recomiendame unas metricas para empezar, que puedo hacer en esta app")
        is True
    )
    assert (
        _es_pregunta_ayuda("Genera un reporte ejecutivo del canal Branch en cohortes maduras")
        is False
    )
    assert _es_pregunta_ayuda("Dame una tabla con la pérdida neta por canal en MOB >= 6") is False


def test_politicas_indexar_adds_contextual_chunk_header() -> None:
    fake_col = MagicMock()
    sample_md = "# Manual\n\n## 1. Umbrales\nLímite NCL 15%.\n\n## 2. Cobranza\nRecuperación 40%."
    with patch.object(politicas, "_get_collection", return_value=fake_col):
        total = politicas.indexar("manual_prueba.md", sample_md)

    assert total >= 2
    fake_col.delete.assert_called_once_with(where={"source": "manual_prueba.md"})
    upsert_kwargs = fake_col.upsert.call_args.kwargs
    docs = upsert_kwargs["documents"]
    assert docs[0].startswith(f"[Documento: manual_prueba.md | Fragmento: 1/{total}]\n")


def test_rag_tools_filters_high_distance_chunks() -> None:
    fake_col = MagicMock()
    fake_col.count.return_value = 2
    fake_col.query.return_value = {
        "documents": [["Fragmento relevante NCL 15%", "Ruido irrelevante"]],
        "metadatas": [[{"source": "manual.md"}, {"source": "otro.md"}]],
        "distances": [[0.42, 1.95]],
    }
    with patch.object(rag_tools, "_get_collection", return_value=fake_col):
        raw = rag_tools.consultar_politica_riesgo.invoke({"consulta": "limite NCL", "top_k": 2})

    res = json.loads(raw)
    assert res["status"] == "ok"
    politicas_res = res["data"]["politicas"]
    assert len(politicas_res) == 1
    assert politicas_res[0]["fuente"] == "manual.md"


def test_es_followup_interpretacion_and_table_summary() -> None:
    assert _es_followup_interpretacion("que significan estos datos") is True
    assert _es_followup_interpretacion("explícame esta gráfica por favor") is True
    assert _es_followup_interpretacion("interpreta esa tabla") is True
    assert _es_followup_interpretacion("Dame una tabla por canal en MOB >= 6") is False
    assert _es_followup_interpretacion("Compara 2024 vs 2025") is False

    resumen = _resumir_tabla_resultado(
        {
            "columnas": ["CHANNEL", "NCL_RATE_PCT"],
            "filas": [{"CHANNEL": "Branch", "NCL_RATE_PCT": 11.4}],
        }
    )
    assert "CHANNEL | NCL_RATE_PCT" in resumen
    assert "Branch | 11.4" in resumen


def test_summarize_plotly_figure_extracts_numeric_points() -> None:
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=[0, 6, 12], y=[0.0, 4.5, 9.2], name="NCL%"))
    fig.add_trace(go.Bar(x=["Branch", "F2F"], y=[11.1, 14.3], name="Canales"))
    summary = summarize_plotly_figure(fig)

    assert len(summary) == 2
    assert summary[0]["serie"] == "NCL%"
    assert summary[0]["inicio"] == {"x": "0", "y": 0.0}
    assert summary[0]["fin"] == {"x": "12", "y": 9.2}
    assert summary[1]["valores"] == {"Branch": 11.1, "F2F": 14.3}
