"""Tools de solo lectura para consultar documentos adjuntos y reportes/dictámenes previos."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from src.config import CASES_DIR, OUTPUTS_DIR
from src.skills.contracts import ErrorCode, empty, fail, ok, safe_tool
from src.skills.interpretacion import rag_dinamico

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_MAX_EXCERPT_CHARS = 3500


class ConsultarAdjuntosInput(BaseModel):
    """Input schema for searching user-uploaded PDF/Word/image documents in ChromaDB."""

    consulta: str = Field(
        min_length=2,
        description="Search query to find relevant passages in uploaded chat documents.",
    )
    chat_id: Optional[str] = Field(
        default=None,
        description="Optional chat_id to restrict search to one conversation.",
    )
    top_k: int = Field(
        default=4,
        ge=1,
        le=8,
        description="Maximum number of passages to retrieve (1 to 8).",
    )


class ConsultarReportesInput(BaseModel):
    """Input schema for listing or reading previously saved cases, verdicts, and chat reports."""

    identificador: Optional[str] = Field(
        default=None,
        description=(
            "Optional case_id (e.g. 'CASO-2026-0001') or report stem/filename to inspect. "
            "Omit to list available prior cases and reports."
        ),
    )
    limite: int = Field(
        default=10,
        ge=1,
        le=20,
        description="Maximum number of cases/reports to list when identificador is omitted.",
    )


def _strip_html(raw_html: str) -> str:
    text = _HTML_TAG_RE.sub(" ", raw_html)
    return re.sub(r"\s+", " ", text).strip()


def _format_mtime(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")


def _list_saved_cases(cases_dir: Path, limite: int) -> list[dict[str, Any]]:
    if not cases_dir.exists():
        return []
    dirs = sorted(
        (p for p in cases_dir.iterdir() if p.is_dir()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    items: list[dict[str, Any]] = []
    for folder in dirs[:limite]:
        files = sorted(
            str(p.relative_to(folder)).replace("\\", "/") for p in folder.rglob("*") if p.is_file()
        )
        items.append(
            {
                "case_id": folder.name,
                "fecha": _format_mtime(folder),
                "tiene_dictamen": (folder / "draft_dictamen.md").is_file(),
                "archivos": files[:15],
            }
        )
    return items


def _list_chat_reports(reportes_dir: Path, limite: int) -> list[dict[str, Any]]:
    if not reportes_dir.exists():
        return []
    grouped: dict[str, dict[str, Any]] = {}
    for file_path in sorted(
        (p for p in reportes_dir.iterdir() if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    ):
        stem = file_path.stem
        entry = grouped.setdefault(
            stem,
            {
                "nombre": stem,
                "fecha": _format_mtime(file_path),
                "formatos": [],
            },
        )
        ext = file_path.suffix.lower()
        if ext and ext not in entry["formatos"]:
            entry["formatos"].append(ext)
    return list(grouped.values())[:limite]


@tool(args_schema=ConsultarAdjuntosInput)
@safe_tool
def consultar_documentos_adjuntos(
    consulta: str,
    chat_id: Optional[str] = None,
    top_k: int = 4,
) -> str:
    """Search user-uploaded PDF, Word, or image documents stored in the chat ChromaDB RAG.
    Use this to inspect uploaded reports or cross-check their figures against DuckDB."""
    try:
        coleccion = rag_dinamico.obtener_coleccion()
        total = coleccion.count()
        if total == 0:
            return empty(
                "No hay documentos adjuntos cargados en el chat actualmente.",
                consulta=consulta,
            )

        query_kwargs: dict[str, Any] = {
            "query_texts": [consulta],
            "n_results": min(top_k, total),
            "include": ["documents", "metadatas", "distances"],
        }
        if chat_id:
            query_kwargs["where"] = {"chat_id": chat_id}

        res = coleccion.query(**query_kwargs)
        docs = res.get("documents", [[]])[0]
        metas = res.get("metadatas", [[]])[0]
        dists = res.get("distances", [[]])[0] if res.get("distances") else [0.0] * len(docs)

        fragmentos = [
            {
                "documento": meta.get("nombre", "adjunto"),
                "chat_id": meta.get("chat_id", ""),
                "fragmento": int(meta.get("pedazo", 0)) + 1,
                "distancia": round(float(dist), 3) if dist is not None else 0.0,
                "contenido": doc,
            }
            for doc, meta, dist in zip(docs, metas, dists)
            if dist is None or float(dist) <= rag_dinamico.max_distancia_default
        ]
        if not fragmentos:
            return empty(
                "No se encontraron fragmentos relevantes en los documentos adjuntos.",
                consulta=consulta,
            )
        return ok({"consulta": consulta, "total": len(fragmentos), "fragmentos": fragmentos})
    except Exception as exc:  # noqa: BLE001
        return fail(
            ErrorCode.RAG_UNAVAILABLE,
            str(exc),
            aviso=(
                "No se pudo consultar la colección de adjuntos en ChromaDB; "
                "verifica que Ollama embeddings esté activo."
            ),
        )


@tool(args_schema=ConsultarReportesInput)
@safe_tool
def consultar_reportes_previos(
    identificador: Optional[str] = None,
    limite: int = 10,
) -> str:
    """List or read previously saved executive verdicts (outputs/cases) and chat reports
    (outputs/reportes) in strict read-only mode."""
    reportes_dir = OUTPUTS_DIR / "reportes"

    if not identificador:
        casos = _list_saved_cases(CASES_DIR, limite)
        reportes = _list_chat_reports(reportes_dir, limite)
        if not casos and not reportes:
            return empty("No existen casos ni reportes previos guardados en outputs/.")
        return ok({"casos": casos, "reportes_chat": reportes})

    clean_id = identificador.strip()
    if not clean_id or ".." in clean_id or "/" in clean_id or "\\" in clean_id:
        return fail(
            ErrorCode.SANDBOX_VIOLATION,
            "Identificador inválido: no se permiten rutas relativas ni separadores.",
        )
    if not _SAFE_ID_RE.match(clean_id):
        return fail(
            ErrorCode.SANDBOX_VIOLATION,
            f"Identificador '{clean_id}' contiene caracteres no permitidos.",
        )

    # 1. Buscar en outputs/cases/<case_id>
    case_folder = (CASES_DIR / clean_id).resolve()
    if case_folder.is_relative_to(CASES_DIR.resolve()) and case_folder.is_dir():
        draft_path = case_folder / "draft_dictamen.md"
        dictamen = (
            draft_path.read_text(encoding="utf-8", errors="ignore")[:_MAX_EXCERPT_CHARS]
            if draft_path.is_file()
            else ""
        )
        archivos = sorted(
            str(p.relative_to(case_folder)).replace("\\", "/")
            for p in case_folder.rglob("*")
            if p.is_file()
        )
        return ok(
            {
                "tipo": "caso_dictamen",
                "identificador": clean_id,
                "fecha": _format_mtime(case_folder),
                "archivos": archivos[:20],
                "dictamen": dictamen or "Sin borrador draft_dictamen.md guardado.",
            }
        )

    # 2. Buscar en outputs/reportes/<nombre>
    stem = Path(clean_id).stem
    if reportes_dir.exists():
        matches = [p for p in reportes_dir.iterdir() if p.is_file() and p.stem == stem]
        if matches:
            html_file = next((p for p in matches if p.suffix.lower() == ".html"), None)
            contenido = (
                _strip_html(html_file.read_text(encoding="utf-8", errors="ignore"))[
                    :_MAX_EXCERPT_CHARS
                ]
                if html_file is not None
                else "Reporte binario (.docx/.pdf) sin vista previa HTML."
            )
            return ok(
                {
                    "tipo": "reporte_chat",
                    "identificador": stem,
                    "fecha": _format_mtime(matches[0]),
                    "archivos": sorted(p.name for p in matches),
                    "contenido": contenido,
                }
            )

    disponibles = [c["case_id"] for c in _list_saved_cases(CASES_DIR, 10)] + [
        r["nombre"] for r in _list_chat_reports(reportes_dir, 10)
    ]
    return empty(
        f"No se encontró el caso o reporte '{clean_id}'.",
        disponibles=disponibles,
    )


TOOLS_ARCHIVOS = [consultar_documentos_adjuntos, consultar_reportes_previos]
