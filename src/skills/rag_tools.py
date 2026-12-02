"""Skill 3: Memoria normativa RAG en ChromaDB local con embeddings de Ollama."""

from __future__ import annotations

from pathlib import Path

import chromadb
from chromadb.utils import embedding_functions
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from src.config import CHROMADB_DIR, OLLAMA_BASE_URL, OLLAMA_EMBED_MODEL, POLICIES_DIR
from src.skills.contracts import ErrorCode, empty, fail, ok, safe_tool

COLLECTION_NAME = "politicas_riesgo_banamex"
RAG_MAX_DISTANCE = 1.35


class RagQueryInput(BaseModel):
    """Consulta semántica contra el manual de apetito de riesgo."""

    consulta: str = Field(
        description="Question or business rule to look up in the internal risk policy manual."
    )


def _split_markdown_sections(text: str) -> list[str]:
    """Divide un documento Markdown en fragmentos por secciones o párrafos."""
    chunks: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        if line.startswith("## ") and current:
            chunks.append("\n".join(current).strip())
            current = [line]
        else:
            current.append(line)
    if current:
        chunks.append("\n".join(current).strip())
    return [c for c in chunks if c]


def _get_collection():
    """Obtiene o crea la colección ChromaDB con OllamaEmbeddingFunction."""
    CHROMADB_DIR.mkdir(parents=True, exist_ok=True)
    embed_fn = embedding_functions.OllamaEmbeddingFunction(
        url=f"{OLLAMA_BASE_URL}/api/embeddings",
        model_name=OLLAMA_EMBED_MODEL,
    )
    client = chromadb.PersistentClient(path=str(CHROMADB_DIR))
    return client.get_or_create_collection(
        name=COLLECTION_NAME,
        embedding_function=embed_fn,
    )


def ingest_policies(policies_dir: Path | None = None) -> int:
    """Ingesta todos los manuales de políticas internas (.md, .pdf, .docx) en ChromaDB."""
    # lo importamos aqui adentro porque politicas.py tambien importa este archivo
    from src.skills.interpretacion import politicas

    target_dir = policies_dir or POLICIES_DIR
    if not target_dir.exists():
        raise FileNotFoundError(f"No existe el directorio de políticas: {target_dir}")

    total = 0
    # usamos la misma funcion que la pestaña de politicas para que todos queden indexados igual
    for archivo in sorted(target_dir.iterdir()):
        if archivo.suffix.lower() in politicas.extensiones:
            total += politicas.indexar(
                archivo.name, politicas.texto_de(archivo.name, archivo.read_bytes())
            )
    return total


@tool(args_schema=RagQueryInput)
@safe_tool
def consultar_politica_riesgo(consulta: str) -> str:
    """Search internal risk policies and appetite thresholds (ChromaDB). Required before any
    risk verdict. Returns the matching policy excerpts with their source."""
    try:
        collection = _get_collection()
        if collection.count() == 0:
            ingest_policies()

        results = collection.query(
            query_texts=[consulta],
            n_results=4,
            include=["documents", "metadatas", "distances"],
        )
        documents = results.get("documents", [[]])[0]
        metadatas = results.get("metadatas", [[]])[0]
        distances = (
            results.get("distances", [[]])[0]
            if results.get("distances")
            else [0.0] * len(documents)
        )

        matches = [
            {
                "fuente": meta.get("source", "manual"),
                "distancia": round(float(dist), 3) if dist is not None else 0.0,
                "contenido": doc,
            }
            for doc, meta, dist in zip(documents, metadatas, distances)
            if dist is None or float(dist) <= RAG_MAX_DISTANCE
        ]

        if not matches:
            return empty(
                "No se encontraron políticas relevantes para la consulta.", consulta=consulta
            )

        return ok({"consulta": consulta, "politicas": matches})
    except Exception as exc:  # noqa: BLE001
        return fail(
            ErrorCode.RAG_UNAVAILABLE,
            str(exc),
            aviso=(
                "No se pudo consultar ChromaDB/Ollama embeddings; verifica que Ollama esté activo."
            ),
        )
