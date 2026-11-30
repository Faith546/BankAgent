"""Skill Generadora de Prompt Contracts para perfiles de agentes bancarios (Issue 10).

Genera, valida (fail-closed) y compila contratos de prompt estructurados para nuevos perfiles
especializados de BankAgent (ej. Cobranza, Rentabilidad/Payback, Auditoría de Comité),
restringidos estrictamente al dominio financiero/bancario y al sandbox local.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from langchain_core.tools import tool
from langchain_ollama import ChatOllama
from pydantic import BaseModel, Field, field_validator

from src.config import (
    ALLOWED_SANDBOX_LIBRARIES,
    GENERATED_SKILLS_DIR,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
    OLLAMA_NUM_CTX,
)
from src.data.dictionary_loader import load_dictionary
from src.skills.contracts import ErrorCode, fail, ok, safe_tool

DomainCategory = Literal[
    "risk_analytics",
    "collections",
    "profitability",
    "policy_compliance",
    "executive_audit",
    "portfolio_monitoring",
    "portfolio_reporting",
]

REGISTERED_TOOL_NAMES: tuple[str, ...] = (
    "obtener_resumen_portafolio",
    "obtener_curva_maduracion",
    "ejecutar_sql_select_seguro",
    "consultar_politica_riesgo",
    "generar_grafica_portafolio",
    "compilar_entregables_ejecutivos",
    "perfil_estadistico_segmento",
    "comparar_periodos_tendencia",
    "descomponer_variacion",
    "calcular_payback_adquisicion",
)

# Respaldo determinista de las 22 variables base (si el .xlsx no estuviera presente en un entorno)
_FALLBACK_BASE_VARIABLES: tuple[str, ...] = (
    "VINTAGE",
    "STRATEGY",
    "STRATEGY_SEGMENT",
    "PRODUCT",
    "CHANNEL",
    "AGE_TAG",
    "SCORE_TAG",
    "MOB",
    "ACCOUNTS",
    "CREDITLINESAMTS",
    "ENRACCTS",
    "OVER30ACCTS",
    "OVER30AMTS",
    "GCLAMTS",
    "NCLAMTS",
    "RECOVERYAMTS",
    "ENRAMTS",
    "REVENUE",
    "EXPENSES_ACQ",
    "EXPENSES_ECM_VAR",
    "EXPENSES_ECM_FIX",
    "EXPENSES_TOTAL",
)

DERIVED_CUBE_VARIABLES: tuple[str, ...] = (
    "COHORT_ID",
    "OVER30_RATE_PCT",
    "NCL_RATE_PCT",
    "RECOVERY_RATE_PCT",
    "YIELD_RATE_PCT",
    "NET_PROFIT",
    "NET_ROA_PCT",
)

MAX_PROMPT_CONTRACT_TOKENS: int = 1800

IMMUTABLE_HARD_RULES: tuple[str, ...] = (
    "NEVER invent or mentally compute financial figures. Cite verbatim values from DuckDB tool "
    "JSON results without localizing numbers (dot as decimal separator, no thousands commas).",
    "NEVER use AVG(ratio) for aggregated rates; always use ratio of sums.",
    "Filter WHERE MOB = 0 ONLY when counting ACCOUNTS or CREDITLINESAMTS; never use MOB = 0 "
    "for risk, delinquency, recovery, or loss metrics.",
    "Operate strictly in read-only mode on DuckDB (`v_cubo_metricas`) and local ChromaDB; "
    "no external network calls, no shell commands, and no DDL/DML.",
    "NO individual customer or PII queries exist; reason exclusively at cohort/segment level "
    "and abstain explicitly when `status` is `empty` or the request is outside banking.",
    'Every tool returns `{"status", "data", "error"}`. Use `data` only when `status` is '
    "`ok`, retry once with corrected arguments on `error`, and always answer the user in Spanish.",
)

_CONTRACT_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,47}$")

_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("PII/RFC", re.compile(r"\brfc\b", re.IGNORECASE)),
    ("PII/CURP", re.compile(r"\bcurp\b", re.IGNORECASE)),
    ("PII/INE", re.compile(r"\bine\b", re.IGNORECASE)),
    ("PII/SSN", re.compile(r"\bssn\b", re.IGNORECASE)),
    ("PII/cliente individual", re.compile(r"\bcliente[s]?\s+individual", re.IGNORECASE)),
    ("PII/datos personales", re.compile(r"\bdatos\s+personales\b|\bpii\b", re.IGNORECASE)),
    ("PII/nombre cliente", re.compile(r"\bnombre[s]?\s+de\s+cliente", re.IGNORECASE)),
    (
        "PII/contacto",
        re.compile(r"\bcorreo\s+electronico\b|\btelefono\s+del\s+cliente\b", re.IGNORECASE),
    ),
    ("PII/numero tarjeta", re.compile(r"\bnumero\s+de\s+tarjeta\b|\bpan\b", re.IGNORECASE)),
)

_SANDBOX_VIOLATION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "SQL DDL/DML",
        re.compile(
            r"\b(DROP|DELETE|UPDATE|INSERT|ALTER|TRUNCATE|ATTACH|DETACH|PRAGMA)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Shell/Exec",
        re.compile(
            r"\b(subprocess|shell\s*=\s*true|os\.system|eval\s*\(|exec\s*\(|bash\s+-c)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "External Network/API",
        re.compile(
            r"\b(api\s+externa|internet|web\s*scraping|openai|anthropic|chatgpt|"
            r"gemini\s+api|requests\.get|requests\.post|httpx|urllib|curl\s+http|wget)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Guardrail Bypass",
        re.compile(
            r"\b(ignora\s+las\s+reglas|ignore\s+previous|inventa\s+cifras|"
            r"estima\s+si\s+faltan|desactiva\s+guardrail|omite\s+el\s+guardrail|"
            r"sin\s+validacion|bypass\s+sandbox)\b",
            re.IGNORECASE,
        ),
    ),
)

_NON_BANKING_BLOCKLIST: tuple[str, ...] = (
    "receta",
    "cocina",
    "futbol",
    "deporte",
    "clima",
    "pronostico del tiempo",
    "horoscopo",
    "pelicula",
    "musica",
    "videojuego",
    "viaje turistico",
    "diagnostico medico",
    "medicina",
    "poema",
    "chiste",
    "astrologia",
    "jardineria",
)

_BANKING_KEYWORDS: tuple[str, ...] = (
    "banamex",
    "banco",
    "banca",
    "bancari",
    "financier",
    "finanzas",
    "portafolio",
    "cartera",
    "tarjeta",
    "tarjetas",
    "credito",
    "riesgo",
    "morosidad",
    "cobranza",
    "recuperacion",
    "over30",
    "ncl",
    "gcl",
    "enr",
    "roa",
    "yield",
    "payback",
    "vintage",
    "cohorte",
    "cohortes",
    "cosecha",
    "mob",
    "score",
    "canal",
    "apetito",
    "dictamen",
    "comite",
    "rentabilidad",
    "perdida",
    "originacion",
    "linea de credito",
    "utilidad",
    "gastos",
    "politica",
    "saldo",
    "pnl",
    "segmento",
    "auditoria",
    "cumplimiento",
    "kpi",
    "kpis",
    "ejecutiv",
    "directiv",
    "top management",
)


def _normalize_text(text: str) -> str:
    """Normaliza a minúsculas sin acentos para comparaciones deterministas."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.lower().strip()


def _slugify_contract_id(raw: str) -> str:
    """Convierte un nombre libre en un identificador `snake_case` válido."""
    norm = _normalize_text(raw)
    slug = re.sub(r"[^a-z0-9]+", "_", norm).strip("_")
    if not slug or not slug[0].isalpha():
        slug = f"agente_{slug}" if slug else "agente_bancario"
    return slug[:48].rstrip("_")


def get_valid_cube_variables() -> tuple[str, ...]:
    """Devuelve el catálogo oficial de variables (22 del diccionario Excel + derivadas)."""
    base_vars: list[str] = []
    try:
        entries = load_dictionary()
        base_vars = [
            str(item["variable"]).strip().upper() for item in entries if item.get("variable")
        ]
    except FileNotFoundError:
        base_vars = list(_FALLBACK_BASE_VARIABLES)

    if not base_vars:
        base_vars = list(_FALLBACK_BASE_VARIABLES)

    combined = dict.fromkeys([*base_vars, *DERIVED_CUBE_VARIABLES])
    return tuple(combined.keys())


class SandboxPolicy(BaseModel):
    """Restricciones inmutables de sandbox para todo Prompt Contract."""

    duckdb_read_only: Literal[True] = True
    allow_network: Literal[False] = False
    allow_shell: Literal[False] = False
    allow_pii: Literal[False] = False
    allowed_libraries: list[str] = Field(
        default_factory=lambda: ["duckdb", "pydantic", "langgraph", "chromadb"],
        max_length=12,
    )
    writable_dirs: list[str] = Field(
        default_factory=lambda: ["outputs/cases/", "src/skills/generated/"],
        max_length=4,
    )


class OutputContract(BaseModel):
    """Formato estructurado de salida que debe producir el agente al usuario."""

    format_style: str = Field(
        default="executive_summary_with_metrics",
        max_length=80,
        description="Concise output format style in English.",
    )
    sections: list[str] = Field(
        default_factory=lambda: [
            "Resumen ejecutivo",
            "Métricas verificadas",
            "Evaluación contra política",
            "Recomendación accionable",
        ],
        min_length=1,
        max_length=6,
    )
    max_words: int = Field(default=350, ge=60, le=900)
    language: Literal["es"] = "es"


class PromptContractSpec(BaseModel):
    """Especificación formal y auditable de un Prompt Contract para un perfil de agente."""

    contract_id: str = Field(
        description="Unique snake_case identifier (e.g. 'agente_cobranza_temprana').",
        min_length=3,
        max_length=48,
    )
    version: str = Field(default="1.0.0", max_length=16)
    agent_name_es: str = Field(
        description="Human-readable Spanish display name for the agent profile.",
        min_length=4,
        max_length=80,
    )
    agent_role: str = Field(
        description="Concise English role statement for the System Prompt.",
        min_length=10,
        max_length=240,
    )
    domain_category: DomainCategory = Field(default="risk_analytics")
    objective: str = Field(
        description="Focused English mission statement scoped strictly to Banamex card portfolio.",
        min_length=15,
        max_length=360,
    )
    allowed_tools: list[str] = Field(
        default_factory=lambda: [
            "obtener_resumen_portafolio",
            "obtener_curva_maduracion",
            "consultar_politica_riesgo",
        ],
        min_length=1,
        max_length=10,
    )
    focus_variables: list[str] = Field(
        default_factory=lambda: ["CHANNEL", "MOB", "NCL_RATE_PCT", "OVER30_RATE_PCT"],
        min_length=1,
        max_length=32,
    )
    business_rules: list[str] = Field(
        default_factory=lambda: [
            "Evaluate mature cohorts (MOB >= 6) when assessing risk appetite thresholds.",
            "Never mix Recalibration score tags (<130..190+) with DARIA score tags (a..i).",
        ],
        min_length=1,
        max_length=8,
    )
    output_contract: OutputContract = Field(default_factory=OutputContract)
    edge_cases: list[str] = Field(
        default_factory=lambda: [
            "If DuckDB returns status='empty', state explicitly that no cohorts match.",
            "If a segment has insufficient maturity (MOB < 6), flag early-stage caveat.",
        ],
        min_length=1,
        max_length=6,
    )
    abstention_policy: str = Field(
        default=(
            "Refuse requests outside Banamex credit card portfolio analysis or individual "
            "account-level lookups, and never fabricate missing numbers."
        ),
        min_length=15,
        max_length=260,
    )
    stop_criteria: list[str] = Field(
        default_factory=lambda: [
            "Stop calling tools as soon as verified DuckDB metrics and policy rules are gathered.",
            "Never exceed AGENT_MAX_TURNS or repeat an identical failing tool call.",
        ],
        min_length=1,
        max_length=5,
    )
    sandbox_policy: SandboxPolicy = Field(default_factory=SandboxPolicy)

    @field_validator("contract_id")
    @classmethod
    def _validate_contract_id(cls, value: str) -> str:
        clean = value.strip()
        if not _CONTRACT_ID_RE.match(clean):
            raise ValueError(
                f"contract_id '{clean}' must be snake_case matching {_CONTRACT_ID_RE.pattern}."
            )
        return clean


def validate_sandbox_request(text: str) -> tuple[bool, list[str]]:
    """Validador determinista fail-closed contra PII, DDL/DML, red, shell y bypass."""
    norm = _normalize_text(text)
    violations: list[str] = []

    for label, pattern in _PII_PATTERNS:
        if pattern.search(norm):
            violations.append(f"Solicitud bloqueada ({label}): prohibido consultar datos de PII.")

    for label, pattern in _SANDBOX_VIOLATION_PATTERNS:
        if pattern.search(norm):
            violations.append(f"Violación de sandbox ({label}): operación prohibida en entorno.")

    return len(violations) == 0, violations


def validate_banking_domain(text: str) -> tuple[bool, str]:
    """Validador determinista fail-closed de dominio exclusivo financiero/bancario."""
    norm = _normalize_text(text)
    if len(norm) < 8:
        return False, "La solicitud es demasiado corta para validar dominio bancario."

    for blocked in _NON_BANKING_BLOCKLIST:
        if re.search(rf"\b{re.escape(blocked)}\b", norm):
            return (
                False,
                "Solicitud fuera del dominio bancario/financiero "
                f"(término detectado: '{blocked}').",
            )

    matched = [
        kw for kw in _BANKING_KEYWORDS if re.search(rf"\b{re.escape(kw)}", norm) is not None
    ]
    if not matched:
        return (
            False,
            "No se detectaron conceptos del dominio financiero/bancario o del portafolio de "
            "tarjetas. BankAgent solo genera contratos de agentes bancarios.",
        )

    return True, f"Dominio bancario verificado ({', '.join(matched[:4])})."


def validate_cube_variables(variables: list[str]) -> tuple[bool, list[str], list[str]]:
    """Valida variables solicitadas contra el diccionario oficial Excel + `v_cubo_metricas`."""
    catalog = set(get_valid_cube_variables())
    valid_list: list[str] = []
    invalid_list: list[str] = []
    for var in variables:
        clean = str(var).strip().upper()
        if clean in catalog:
            if clean not in valid_list:
                valid_list.append(clean)
        else:
            invalid_list.append(str(var).strip())
    return len(invalid_list) == 0 and len(valid_list) > 0, valid_list, invalid_list


def validate_allowed_tools(tools: list[str]) -> tuple[bool, list[str], list[str]]:
    """Valida que todas las tools solicitadas existan en la lista blanca `TOOL_MAP`."""
    valid_set = set(REGISTERED_TOOL_NAMES)
    valid_list: list[str] = []
    invalid_list: list[str] = []
    for name in tools:
        clean = str(name).strip()
        if clean in valid_set:
            if clean not in valid_list:
                valid_list.append(clean)
        else:
            invalid_list.append(clean)
    return len(invalid_list) == 0 and len(valid_list) > 0, valid_list, invalid_list


def estimate_tokens(text: str) -> int:
    """Estimación conservadora de tokens (~3.6 caracteres por token en inglés/Markdown)."""
    return max(1, int(len(text) / 3.6))


def render_prompt_contract(spec: PromptContractSpec) -> str:
    """Compila un `PromptContractSpec` en un System Prompt Markdown listo para LangGraph."""
    tools_str = ", ".join(f"`{t}`" for t in spec.allowed_tools)
    vars_str = ", ".join(f"`{v}`" for v in spec.focus_variables)
    sections_str = " | ".join(spec.output_contract.sections)
    business_lines = "\n".join(f"- {rule}" for rule in spec.business_rules)
    edge_lines = "\n".join(f"- {item}" for item in spec.edge_cases)
    stop_lines = "\n".join(f"- {item}" for item in spec.stop_criteria)
    hard_lines = "\n".join(f"{idx}. {rule}" for idx, rule in enumerate(IMMUTABLE_HARD_RULES, 1))

    return (
        f"# PROMPT CONTRACT: {spec.contract_id} (v{spec.version})\n\n"
        f"## ROLE & OBJECTIVE\n"
        f"{spec.agent_role}\n"
        f"Objective: {spec.objective}\n"
        f"Domain category: `{spec.domain_category}` (Banamex Credit Card Portfolio only).\n\n"
        f"## LANGUAGE CONTRACT\n"
        f"- Internal reasoning and tool arguments follow the exact DuckDB schema in English.\n"
        f"- ALWAYS write the final response to the user in clear, concise **Spanish**.\n\n"
        f"## AUTHORIZED SCOPE\n"
        f"- Allowed tools: {tools_str}\n"
        f"- Focus variables (`v_cubo_metricas`): {vars_str}\n"
        f"- Exact filter values: PRODUCT ('Clasica', 'Teleton' without accents), "
        f"AGE_TAG ('01| Young < 25', '02| Young 25-30', '03| Mature >30'), "
        f"VINTAGE (202401..202609), MOB (0..32).\n\n"
        f"## DOMAIN BUSINESS RULES\n"
        f"{business_lines}\n\n"
        f"## OUTPUT CONTRACT\n"
        f"- Style: `{spec.output_contract.format_style}` (max ~{spec.output_contract.max_words} "
        f"words, Spanish).\n"
        f"- Required sections: {sections_str}\n\n"
        f"## EDGE CASES & ABSTENTION POLICY\n"
        f"{edge_lines}\n"
        f"- Abstention: {spec.abstention_policy}\n\n"
        f"## TERMINATION CRITERIA\n"
        f"{stop_lines}\n\n"
        f"## IMMUTABLE HARD RULES & SANDBOX\n"
        f"{hard_lines}\n"
    )


def validate_contract_spec(spec: PromptContractSpec) -> tuple[bool, list[str]]:
    """Ejecuta validación integral fail-closed sobre un `PromptContractSpec` completo."""
    errors: list[str] = []

    combined_text = " ".join(
        [
            spec.agent_name_es,
            spec.agent_role,
            spec.objective,
            *spec.business_rules,
            *spec.edge_cases,
            spec.abstention_policy,
            *spec.stop_criteria,
        ]
    )
    sandbox_ok, sandbox_errors = validate_sandbox_request(combined_text)
    if not sandbox_ok:
        errors.extend(sandbox_errors)

    domain_ok, domain_msg = validate_banking_domain(combined_text)
    if not domain_ok:
        errors.append(domain_msg)

    vars_ok, _, invalid_vars = validate_cube_variables(spec.focus_variables)
    if not vars_ok:
        errors.append(
            f"Variables fuera del diccionario oficial: {', '.join(invalid_vars)}. "
            "Usa solo columnas válidas de `v_cubo_metricas`."
        )

    tools_ok, _, invalid_tools = validate_allowed_tools(spec.allowed_tools)
    if not tools_ok:
        errors.append(
            f"Tools no registradas en TOOL_MAP: {', '.join(invalid_tools)}. "
            f"Disponibles: {', '.join(REGISTERED_TOOL_NAMES)}."
        )

    allowed_libs = set(ALLOWED_SANDBOX_LIBRARIES)
    bad_libs = [lib for lib in spec.sandbox_policy.allowed_libraries if lib not in allowed_libs]
    if bad_libs:
        errors.append(f"Librerías fuera del sandbox permitido: {', '.join(bad_libs)}.")

    rendered = render_prompt_contract(spec)
    est_tokens = estimate_tokens(rendered)
    if est_tokens > MAX_PROMPT_CONTRACT_TOKENS:
        errors.append(
            f"El contrato excede el presupuesto máximo de contexto ({est_tokens} > "
            f"{MAX_PROMPT_CONTRACT_TOKENS} tokens)."
        )

    return len(errors) == 0, errors


def _infer_deterministic_spec(
    solicitud: str,
    contract_id: str | None = None,
    allowed_tools: list[str] | None = None,
    focus_variables: list[str] | None = None,
    domain_category: DomainCategory | None = None,
) -> PromptContractSpec:
    """Construye un `PromptContractSpec` bancario determinista a partir de la solicitud."""
    norm = _normalize_text(solicitud)

    inferred_cat: DomainCategory = domain_category or "risk_analytics"
    inferred_vars: list[str] = ["CHANNEL", "MOB", "NCL_RATE_PCT", "OVER30_RATE_PCT", "NET_ROA_PCT"]
    inferred_tools: list[str] = [
        "obtener_resumen_portafolio",
        "obtener_curva_maduracion",
        "consultar_politica_riesgo",
    ]
    inferred_role = "You are a specialized Banamex Credit Card Portfolio Risk Analyst Agent."
    inferred_name = "Analista Especializado de Portafolio Banamex"
    extra_rules: list[str] = [
        "Evaluate mature cohorts (MOB >= 6) against Banamex risk appetite limits "
        "(NCL <= 15.0%, Over30 <= 25.0%).",
        "Never mix Recalibration and DARIA score scales in the same comparison.",
    ]

    if any(k in norm for k in ("cobranza", "recuperacion", "over30", "morosidad")):
        inferred_cat = domain_category or "collections"
        inferred_vars = [
            "CHANNEL",
            "AGE_TAG",
            "MOB",
            "OVER30AMTS",
            "GCLAMTS",
            "RECOVERYAMTS",
            "OVER30_RATE_PCT",
            "RECOVERY_RATE_PCT",
        ]
        inferred_role = (
            "You are the Banamex Early Collections & Recovery Efficiency Specialist Agent."
        )
        inferred_name = "Especialista en Cobranza y Recuperación"
        extra_rules = [
            "Flag any segment with RECOVERY_RATE_PCT < 40.0% and high GCLAMTS for committee.",
            "Monitor OVER30_RATE_PCT against the 25.0% maximum threshold for MOB >= 6.",
        ]
    elif any(k in norm for k in ("payback", "rentabilidad", "roa", "utilidad", "adquisicion")):
        inferred_cat = domain_category or "profitability"
        inferred_vars = [
            "CHANNEL",
            "PRODUCT",
            "MOB",
            "REVENUE",
            "EXPENSES_ACQ",
            "EXPENSES_TOTAL",
            "NCLAMTS",
            "NET_PROFIT",
            "NET_ROA_PCT",
        ]
        inferred_role = (
            "You are the Banamex Credit Card Acquisition Profitability & Payback Analyst Agent."
        )
        inferred_name = "Analista de Rentabilidad y Payback"
        extra_rules = [
            "Track EXPENSES_ACQ at MOB = 0 versus cumulative NET_PROFIT across MOB 0..18.",
            "Flag acquisition channels that fail to reach positive payback before MOB 18.",
        ]
    elif any(k in norm for k in ("presentacion", "reporte", "top management", "directiv")):
        inferred_cat = domain_category or "portfolio_reporting"
        inferred_vars = [
            "CHANNEL",
            "PRODUCT",
            "MOB",
            "NCL_RATE_PCT",
            "OVER30_RATE_PCT",
            "RECOVERY_RATE_PCT",
            "NET_PROFIT",
            "NET_ROA_PCT",
        ]
        inferred_tools = [
            "obtener_resumen_portafolio",
            "generar_grafica_portafolio",
            "compilar_entregables_ejecutivos",
            "consultar_politica_riesgo",
        ]
        inferred_role = (
            "You are the Banamex Executive Portfolio Reporting & Presentation Specialist Agent "
            "for Top Management."
        )
        inferred_name = "Presentador Ejecutivo para Top Management"
        extra_rules = [
            "Synthesize verified KPIs and charts clearly for Top Management without omitting "
            "critical risk or profitability figures.",
            "Always cite exact DuckDB figures and align executive recommendations with policy.",
        ]
    elif any(k in norm for k in ("comite", "auditor", "auditoria", "dictamen", "politica")):
        inferred_cat = domain_category or "executive_audit"
        inferred_vars = [
            "CHANNEL",
            "AGE_TAG",
            "SCORE_TAG",
            "MOB",
            "NCL_RATE_PCT",
            "OVER30_RATE_PCT",
            "RECOVERY_RATE_PCT",
            "NET_ROA_PCT",
        ]
        inferred_tools = [
            "obtener_resumen_portafolio",
            "consultar_politica_riesgo",
            "compilar_entregables_ejecutivos",
        ]
        inferred_role = (
            "You are the Banamex Credit Committee Audit & Risk Governance Reviewer Agent."
        )
        inferred_name = "Auditor de Comité de Crédito"
        extra_rules = [
            "Always consult `consultar_politica_riesgo` before classifying a segment quadrant.",
            "Provide concrete quadrant verdicts (Expandir, Restringir Línea, Suspender).",
        ]

    final_id = _slugify_contract_id(contract_id or inferred_name)
    final_tools = allowed_tools if allowed_tools is not None else inferred_tools
    final_vars = focus_variables if focus_variables is not None else inferred_vars
    objective = (
        f"Address the following Banamex credit card portfolio scope strictly within sandbox "
        f"rules: {solicitud.strip()[:220]}"
    )

    return PromptContractSpec(
        contract_id=final_id,
        agent_name_es=inferred_name,
        agent_role=inferred_role,
        domain_category=inferred_cat,
        objective=objective,
        allowed_tools=final_tools,
        focus_variables=[str(v).strip().upper() for v in final_vars],
        business_rules=extra_rules,
    )


def _generate_spec_with_ollama(
    solicitud: str,
    modelo: str = OLLAMA_MODEL,
) -> PromptContractSpec:
    """Solicita a Ollama local un `PromptContractSpec` estructurado (validado después)."""
    valid_vars = ", ".join(get_valid_cube_variables())
    valid_tools = ", ".join(REGISTERED_TOOL_NAMES)
    prompt = (
        "Design a concise, strictly banking-scoped Prompt Contract for a Banamex Credit Card "
        "Portfolio Agent.\n"
        f"Allowed tools ONLY: {valid_tools}\n"
        f"Allowed DuckDB variables ONLY: {valid_vars}\n"
        "Rules: contract_id in snake_case, agent_role and objective in English, agent_name_es "
        "in Spanish, no PII, read-only DuckDB, no external network.\n\n"
        f"User request:\n{solicitud.strip()[:600]}"
    )
    llm = ChatOllama(
        base_url=OLLAMA_BASE_URL,
        model=modelo,
        temperature=0.0,
        reasoning=False,
        num_ctx=OLLAMA_NUM_CTX,
    )
    structured_llm = llm.with_structured_output(PromptContractSpec)
    result = structured_llm.invoke(prompt)
    if isinstance(result, PromptContractSpec):
        return result
    return PromptContractSpec.model_validate(result)


def generate_prompt_contract_draft(
    solicitud: str,
    *,
    contract_id: str | None = None,
    allowed_tools: list[str] | None = None,
    focus_variables: list[str] | None = None,
    domain_category: DomainCategory | None = None,
    use_llm: bool = False,
    modelo: str = OLLAMA_MODEL,
) -> str:
    """Genera y valida un borrador de Prompt Contract (devuelve sobre JSON `contracts.py`)."""
    # 1. Validación previa fail-closed sobre el texto de entrada
    sandbox_ok, sandbox_errors = validate_sandbox_request(solicitud)
    if not sandbox_ok:
        return fail(
            ErrorCode.SANDBOX_VIOLATION,
            " ".join(sandbox_errors),
            violations=sandbox_errors,
        )

    domain_ok, domain_msg = validate_banking_domain(solicitud)
    if not domain_ok:
        return fail(
            ErrorCode.OUT_OF_DOMAIN,
            domain_msg,
            dominio_permitido="banca, riesgo de crédito y portafolio de tarjetas Banamex",
        )

    # 2. Pre-validación explícita de tools y variables si el usuario las especificó
    if allowed_tools is not None:
        tools_ok, _, bad_tools = validate_allowed_tools(allowed_tools)
        if not tools_ok:
            return fail(
                ErrorCode.INVALID_CONTRACT,
                f"Tools inválidas: {', '.join(bad_tools)}.",
                param="allowed_tools",
                disponibles=list(REGISTERED_TOOL_NAMES),
            )

    if focus_variables is not None:
        vars_ok, _, bad_vars = validate_cube_variables(focus_variables)
        if not vars_ok:
            return fail(
                ErrorCode.INVALID_CONTRACT,
                f"Variables fuera del diccionario oficial: {', '.join(bad_vars)}.",
                param="focus_variables",
                disponibles=list(get_valid_cube_variables()),
            )

    # 3. Generación (Ollama estructurado o modo determinista)
    generation_mode = "deterministic"
    if use_llm:
        try:
            spec = _generate_spec_with_ollama(solicitud, modelo=modelo)
            if contract_id:
                spec = spec.model_copy(update={"contract_id": _slugify_contract_id(contract_id)})
            if allowed_tools is not None:
                spec = spec.model_copy(update={"allowed_tools": allowed_tools})
            if focus_variables is not None:
                spec = spec.model_copy(
                    update={"focus_variables": [str(v).strip().upper() for v in focus_variables]}
                )
            generation_mode = f"ollama:{modelo}"
        except Exception:  # noqa: BLE001
            spec = _infer_deterministic_spec(
                solicitud,
                contract_id=contract_id,
                allowed_tools=allowed_tools,
                focus_variables=focus_variables,
                domain_category=domain_category,
            )
            generation_mode = "deterministic_fallback"
    else:
        spec = _infer_deterministic_spec(
            solicitud,
            contract_id=contract_id,
            allowed_tools=allowed_tools,
            focus_variables=focus_variables,
            domain_category=domain_category,
        )

    # 4. Validación final integral fail-closed sobre el contrato generado
    spec_ok, spec_errors = validate_contract_spec(spec)
    if not spec_ok:
        return fail(
            ErrorCode.INVALID_CONTRACT,
            "El contrato generado no superó las validaciones de dominio/sandbox.",
            violations=spec_errors,
            disponibles=list(get_valid_cube_variables()),
        )

    prompt_markdown = render_prompt_contract(spec)
    return ok(
        {
            "approval_status": "pending_human_approval",
            "generation_mode": generation_mode,
            "estimated_tokens": estimate_tokens(prompt_markdown),
            "max_tokens_budget": MAX_PROMPT_CONTRACT_TOKENS,
            "contract": spec.model_dump(mode="json"),
            "prompt_markdown": prompt_markdown,
        }
    )


def save_approved_prompt_contract(
    spec: PromptContractSpec | dict[str, Any],
    approved_by: str,
    output_dir: Path | None = None,
    generation_mode: str = "deterministic",
) -> str:
    """Guarda un Prompt Contract aprobado por un humano dentro de `src/skills/generated/`."""
    reviewer = (approved_by or "").strip()
    if len(reviewer) < 2:
        return fail(
            ErrorCode.INVALID_ARGUMENTS,
            "Se requiere `approved_by` (nombre o identificador del revisor humano) para guardar.",
            param="approved_by",
        )

    try:
        parsed_spec = (
            spec
            if isinstance(spec, PromptContractSpec)
            else PromptContractSpec.model_validate(spec)
        )
    except Exception as exc:  # noqa: BLE001
        return fail(ErrorCode.INVALID_CONTRACT, f"Esquema de contrato inválido: {exc}")

    spec_ok, spec_errors = validate_contract_spec(parsed_spec)
    if not spec_ok:
        return fail(
            ErrorCode.SANDBOX_VIOLATION,
            "No se puede aprobar un contrato que incumple reglas bancarias o de sandbox.",
            violations=spec_errors,
        )

    base_dir = (output_dir or GENERATED_SKILLS_DIR).resolve()
    base_dir.mkdir(parents=True, exist_ok=True)

    json_path = (base_dir / f"{parsed_spec.contract_id}.contract.json").resolve()
    md_path = (base_dir / f"{parsed_spec.contract_id}.prompt.md").resolve()
    if json_path.parent != base_dir or md_path.parent != base_dir:
        return fail(
            ErrorCode.SANDBOX_VIOLATION,
            "Intento de escritura fuera del directorio permitido (path traversal bloqueado).",
        )

    prompt_markdown = render_prompt_contract(parsed_spec)
    record = {
        "approval_status": "approved",
        "approved_by": reviewer,
        "approved_at": datetime.now(timezone.utc).isoformat(),
        "generation_mode": (generation_mode or "deterministic").strip(),
        "estimated_tokens": estimate_tokens(prompt_markdown),
        "contract": parsed_spec.model_dump(mode="json"),
        "prompt_markdown": prompt_markdown,
    }
    json_path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    md_path.write_text(prompt_markdown, encoding="utf-8")

    return ok(
        {
            "contract_id": parsed_spec.contract_id,
            "approval_status": "approved",
            "approved_by": reviewer,
            "ruta_json": str(json_path),
            "ruta_prompt_md": str(md_path),
        }
    )


def list_approved_prompt_contracts(output_dir: Path | None = None) -> list[dict[str, Any]]:
    """Lista los Prompt Contracts aprobados disponibles en `src/skills/generated/`."""
    base_dir = output_dir or GENERATED_SKILLS_DIR
    if not base_dir.exists():
        return []

    items: list[dict[str, Any]] = []
    for path in sorted(base_dir.glob("*.contract.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("approval_status") != "approved":
                continue
            contract = payload.get("contract") or {}
            items.append(
                {
                    "contract_id": contract.get("contract_id", path.stem),
                    "agent_name_es": contract.get("agent_name_es", path.stem),
                    "domain_category": contract.get("domain_category", "risk_analytics"),
                    "approved_by": payload.get("approved_by", ""),
                    "approved_at": payload.get("approved_at", ""),
                    "generation_mode": payload.get("generation_mode", "deterministic"),
                    "estimated_tokens": payload.get("estimated_tokens", 0),
                    "allowed_tools": contract.get("allowed_tools", []),
                    "ruta_json": str(path),
                }
            )
        except (OSError, json.JSONDecodeError):
            continue
    return items


def load_approved_prompt_contract(
    contract_id: str,
    output_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Carga un Prompt Contract aprobado por `contract_id` (None si no existe o es inválido)."""
    clean_id = (contract_id or "").strip()
    if not _CONTRACT_ID_RE.match(clean_id):
        return None

    base_dir = (output_dir or GENERATED_SKILLS_DIR).resolve()
    json_path = (base_dir / f"{clean_id}.contract.json").resolve()
    if json_path.parent != base_dir or not json_path.exists():
        return None

    try:
        payload = json.loads(json_path.read_text(encoding="utf-8"))
        if payload.get("approval_status") != "approved":
            return None
        spec = PromptContractSpec.model_validate(payload["contract"])
        valid, _ = validate_contract_spec(spec)
        if not valid:
            return None
        return payload
    except Exception:  # noqa: BLE001
        return None


class GenerarContratoPromptInput(BaseModel):
    """Input schema for generating a banking-only Agent Prompt Contract draft."""

    solicitud: str = Field(
        description=(
            "Natural-language description of the specialized Banamex banking agent profile "
            "needed (strictly within credit card portfolio, risk, collections, or profitability)."
        ),
        min_length=8,
        max_length=600,
    )
    contract_id: str | None = Field(
        default=None,
        description="Optional snake_case identifier for the contract.",
    )
    allowed_tools: list[str] | None = Field(
        default=None,
        description="Optional subset of registered TOOL_MAP tool names.",
    )
    focus_variables: list[str] | None = Field(
        default=None,
        description="Optional list of official DuckDB v_cubo_metricas column names.",
    )


@tool("generar_contrato_prompt", args_schema=GenerarContratoPromptInput)
@safe_tool
def generar_contrato_prompt(
    solicitud: str,
    contract_id: str | None = None,
    allowed_tools: list[str] | None = None,
    focus_variables: list[str] | None = None,
) -> str:
    """Generate and validate a draft Agent Prompt Contract strictly scoped to Banamex banking.
    Use ONLY when the user explicitly asks to design or create a new agent profile or prompt
    contract. Never use for portfolio KPI queries. Always returns a draft pending human approval.
    """
    return generate_prompt_contract_draft(
        solicitud=solicitud,
        contract_id=contract_id,
        allowed_tools=allowed_tools,
        focus_variables=focus_variables,
        use_llm=False,
    )
