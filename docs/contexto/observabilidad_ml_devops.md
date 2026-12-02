# Nota de Contexto — Observabilidad ML, DevOps y Análisis de Tokens (`feat/statistics`)

**Fecha:** 2026-12-01  
**Rama:** `feat/statistics`

## Qué se implementó
- **Configuración (`src/config.py`):** nueva ruta `TELEMETRY_LOG_PATH = STATE_DIR / "telemetry.jsonl"`.
- **Módulo de telemetría (`src/observability/telemetry.py`):**
  - Contrato `TelemetryEvent` (Pydantic) + escritura atómica JSONL (`log_telemetry_event`, `log_graph_run`).
  - Agregadores Pandas: `summarize_telemetry()` (latencia p50/p95, tokens entrada/salida, `tok/s`, uso pico de contexto, transferencia KB, tasa de éxito, guardrails y errores de tools), `compare_models_summary()` (`qwen3.5:4b` vs. `qwen3.5:9b`) y `tool_usage_breakdown()`.
  - Chequeo de salud en vivo (`check_devops_health()`): estado y latencia de Ollama (`/api/tags`), DuckDB (`read_only=True`), ChromaDB y SQLite (`checkpoints.db`).
- **Instrumentación:** hooks en `src/agent/graph.py` (acumulación total de tokens y latencia LLM en todas las vueltas), `app/vistas/chat.py` (todas las rutas) y `app/vistas/dictamen.py`.
- **Dashboard en Streamlit (`app/vistas/observabilidad.py` + `app/streamlit_app.py`):**
  - Nueva página **"Métricas y DevOps"** en la navegación lateral con filtros opcionales por modelo, ruta y caso, salud en vivo de motores locales, gráficas Plotly Banamex de tokens y latencia (`4b` vs `9b`), distribución de tools y visor de log exportable a `.csv` y `.jsonl`.
- **Benchmark comparativo y tests:**
  - `tests/benchmark_tokens.py` (`uv run python -m tests.benchmark_tokens --modelos qwen3.5:4b qwen3.5:9b --limit 5`) para poblar datos reales comparando los dos modelos instalados.
  - `tests/test_telemetry.py` (offline) integrado en `.github/workflows/ci.yml`.
