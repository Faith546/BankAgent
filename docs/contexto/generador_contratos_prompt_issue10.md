# Nota de Contexto — Issue 10: Skill Generadora de Prompt Contracts

**Fecha:** 2026-11-29  
**Responsable:** Diego (`feat/ContractSkills`)

## 1. Qué se implementó
- **Módulo principal:** `src/skills/prompt_contract_generator.py`
  - Esquema estándar `PromptContractSpec` (Pydantic v2, acotado con `max_length` / `max_items`), `OutputContract` y `SandboxPolicy`.
  - Validadores deterministas *fail-closed*:
    - `validate_banking_domain()` (exige dominio financiero/bancario y bloquea temas ajenos).
    - `validate_sandbox_request()` (bloquea PII como `RFC`/`CURP`/`INE`/clientes individuales, DDL/DML en SQL, `subprocess`/`shell=True`/`eval`/`exec`, llamadas a red/APIs externas y *prompt injection* para debilitar guardrails).
    - `validate_cube_variables()` (cruza contra las 22 variables de `src/data/dictionary_loader.py` + las 6 derivadas de `v_cubo_metricas` + `COHORT_ID`).
    - `validate_allowed_tools()` (solo subconjunto de `TOOL_MAP`).
  - Generador flexible `generate_prompt_contract_draft()` (modo determinista instantáneo y modo asistido con Ollama `with_structured_output`), compilador `render_prompt_contract()` que inyecta siempre `IMMUTABLE_HARD_RULES` y vigila presupuesto de tokens (`MAX_PROMPT_CONTRACT_TOKENS = 1800`).
  - Persistencia **Human-in-the-Loop (HITL)** en `src/skills/generated/` (`save_approved_prompt_contract`, `list_approved_prompt_contracts`, `load_approved_prompt_contract`) con firma `approved_by` obligatoria y bloqueo de *path traversal*.
- **Extensión de contratos y configuración:**
  - `src/skills/contracts.py`: nuevos códigos estables en `ErrorCode` (`OUT_OF_DOMAIN`, `SANDBOX_VIOLATION`, `INVALID_CONTRACT`).
  - `src/config.py`: `GENERATED_SKILLS_DIR` y `ALLOWED_SANDBOX_LIBRARIES` (SSOT alineado a `pyproject.toml`).
- **Integración en LangGraph (`src/agent/graph.py`):**
  - `AgentState` y `make_initial_state()` aceptan opcionalmente `system_prompt` y `allowed_tools` (100% retrocompatible con el `SYSTEM_PROMPT` y `TOOLS` por defecto).
  - `_tools_node` aplica Guardrail 1 respetando también el subconjunto `allowed_tools` del contrato activo.
- **Integración en Streamlit (`app/streamlit_app.py`):**
  - Selector **"Perfil de Agente Activo"** en la barra lateral (`Analista General Banamex (Default)` + contratos aprobados).
  - Nueva pestaña **"Contratos de Agente"** con formulario generador, vista previa del `.prompt.md` + JSON auditable, presupuesto de tokens, aprobación HITL y catálogo de perfiles aprobados.
- **Pruebas y CI:**
  - `tests/test_prompt_contract_generator.py` (18 casos offline: perfiles válidos, rechazos fuera de dominio, PII, violaciones de sandbox, variables/tools inválidas, librería prohibida, flujo HITL + *path traversal* y enforcement de `allowed_tools` en `_tools_node`), integrado en `.github/workflows/ci.yml`.

## 2. Alcance y Limitaciones Conocidas (Transparencia Técnica)
1. **No genera código ni herramientas nuevas:** únicamente diseña Prompt Contracts que operan sobre las herramientas ya registradas en `TOOL_MAP` y las variables existentes en `v_cubo_metricas`.
2. **Aprobación humana (HITL) obligatoria:** un borrador validado sintácticamente no garantiza calidad estratégica de negocio; ningún contrato entra en uso sin revisión y firma humana.
3. **Sensibilidad de modelos locales pequeños (`4b`/`9b`):** perfiles muy extensos pueden degradar el *tool calling* frente al `SYSTEM_PROMPT` base calibrado; por eso se aplica presupuesto máximo de tokens y se mantienen inmutables las reglas técnicas de SQL/MOB.
4. **Defensa en capas contra ingeniería social:** el filtro determinista bloquea casos obvios de PII, sandbox y fuera de dominio, pero la seguridad real descansa en la combinación **validador + HITL + DuckDB `read_only=True`**.
5. **Sin benchmark automático al aprobar:** validar precisión real de un perfil nuevo requiere ejecutar manualmente `uv run python -m tests.smoke_test_agent --benchmark` (a complementar en Issue 11).
6. **Alcance estrictamente agregado:** ningún contrato puede operar a nivel cliente individual ni transacción en tiempo real.
