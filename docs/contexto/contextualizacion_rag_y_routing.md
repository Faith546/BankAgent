# Contextualización del RAG, Enrutamiento y Capacidades del Agente

**Fecha:** 2026-12-02  
**Rama:** `fix/agent-capabilities`

## 1. Problema Detectado
Al probar preguntas conversacionales y de exploración en el chat (ej. *"¿qué puedes hacer?"*, *"recomiéndame métricas para empezar"*, *"haz una tabla con estos datos"*):
1. El enrutador (`app/vistas/chat.py`) enviaba preguntas de ayuda con la palabra *"reporte"* al generador de reportes (`generar_reporte`) sin filtros de segmento, provocando `list index out of range` y un mensaje confuso (*"intenta con una pregunta más corta"*).
2. Sin contexto de la aplicación ni del glosario completo, el LLM respondía preguntas de capacidades inventando cifras ilustrativas y desconocía significados exactos de variables del cubo, siglas de canales (`F2F`, `TMK`, `One Click`), valores de `STRATEGY_SEGMENT`, interpretación de las 6 gráficas y criterios de dictamen.
3. Los fragmentos indexados en ChromaDB no incluían el título del documento ni un umbral de distancia L2 para descartar ruido semántico.

## 2. Cambios Implementados

### A. Prompt Contract (`src/agent/prompts.py`)
- Se añadió la sección `## APP CAPABILITIES` para que el agente explique las funciones de BankAgent en español sin llamar tools ni inventar cifras ilustrativas.
- Se amplió la Regla 9 para **follow-ups con tabla** (*"haz una tabla con estos datos"*): obliga al modelo a re-ejecutar la tool de DuckDB correspondiente para que Streamlit renderice un `pd.DataFrame` real descargable y pase el guardrail numérico.
- Se añadió guía explícita para contrastar documentos adjuntos (PDF/Word/imagen) contra DuckDB sin almacenar PII.

### B. Enrutamiento Determinista (`app/vistas/chat.py`)
- Se agregó `_es_pregunta_ayuda()` para dirigir preguntas de ayuda/capacidades directamente al agente sin activar estilos numéricos del *Gradient Bandit* ni el generador de reportes.
- Se forzó que `solicita_tabla()` pase siempre por el agente con tools de DuckDB para renderizar tablas Pandas reales.
- Se reemplazó el error genérico de `generar_reporte` por una guía clara cuando falta especificar el segmento.

### C. RAG con Chunking Contextual y Filtro de Distancia
- [`src/skills/rag_tools.py`](../../src/skills/rag_tools.py) (`RAG_MAX_DISTANCE = 1.35`) y [`src/skills/interpretacion/rag_dinamico.py`](../../src/skills/interpretacion/rag_dinamico.py) (`max_distancia = 1.25`):
  - Cada fragmento se indexa con cabecera `[Documento: <nombre> | Fragmento: i/N]` para preservar contexto al recuperarse aislado.
  - Se filtran fragmentos irrelevantes cuya distancia L2 supera el umbral.

### D. Base Documental Enriquecida (`data/politicas_internas/`)
- [`glosario_portafolio_banamex.md`](../../data/politicas_internas/glosario_portafolio_banamex.md):
  - Diccionario oficial completo de las **22 variables** de `Base Cards para TEC - Diccionario de Variables.xlsx`.
  - Ventanas temporales de estrategias (`14.Recalibration 1.0`, `15.Recalibration 2.0`, `r.Reca champ`, `DARIA 1.6` 70/30, `DARIA 2.0` 50/50) y valores exactos de `STRATEGY_SEGMENT` extraídos de DuckDB.
  - Siglas de canales (`F2F`, `TMK`, `Branch`, `One Click`, etc.), moneda (`MXN`), corte histórico (`VINTAGE 202609`) y fronteras de madurez (`MOB 6` / `MOB 18`).
  - Metodología de herramientas estadísticas (efecto mezcla vs. efecto tasa / Kitagawa, IQR, CV, `mob_comparable` y payback).
- [`guia_capacidades_bankagent.md`](../../data/politicas_internas/guia_capacidades_bankagent.md):
  - Mapa de las 7 secciones de la aplicación y prompts recomendados.
  - Guía de interpretación de las **6 gráficas financieras** (Curva S, Curva J, Puente P&L Waterfall, Heatmap, Matriz de Cuadrantes y Embudo de Cobranza).
  - **Matriz de decisión para dictámenes** (Aprobar/Expandir, Vigilar, Restringir, Suspender, No dictaminar por madurez) alineada a [`manual_apetito_riesgo.md`](../../data/politicas_internas/manual_apetito_riesgo.md).
  - Reglas de uso y contraste de documentos adjuntos en el chat.

### E. Detección Dinámica de Modelos, UI de Políticas y Resiliencia en Dictamen
- [`src/observability/telemetry.py`](../../src/observability/telemetry.py) y [`app/vistas/chat.py`](../../app/vistas/chat.py): detección dinámica de modelos vía `/api/tags` (`list_installed_ollama_models`, `build_model_catalog`, `resolve_available_model`). Conserva `qwen3.8:27b` en `OLLAMA_MODELOS`, pero bloquea en la UI cualquier modelo no instalado y detecta automáticamente modelos de chat adicionales descargados en Ollama.
- [`src/skills/interpretacion/politicas.py`](../../src/skills/interpretacion/politicas.py) y [`app/vistas/politicas.py`](../../app/vistas/politicas.py): unificación de *chunking contextual* (`[Documento | Fragmento]`), reemplazo de `print` por `logging.warning` y botón **"Re-indexar todas"** en la vista **Políticas de riesgo**.
- [`app/vistas/dictamen.py`](../../app/vistas/dictamen.py): manejo de excepciones (`try/except`) alrededor de `graph.invoke(...)` con registro en telemetría y alerta `st.error` limpia.
- [`tests/test_agent_capabilities_and_models.py`](../../tests/test_agent_capabilities_and_models.py): 7 pruebas unitarias offline integradas en CI (`.github/workflows/ci.yml`).
- **Interpretación de gráficas/tablas y cobertura en herramientas existentes:**
  - [`src/skills/viz_tools.py`](../../src/skills/viz_tools.py): `generar_grafica_portafolio` incluye ahora `resumen_datos` (`summarize_plotly_figure`) con los valores numéricos clave para que el agente interprete la gráfica desde el primer turno pasando el guardrail numérico.
  - [`src/skills/cubo_sql_tools.py`](../../src/skills/cubo_sql_tools.py): `obtener_resumen_portafolio` incluye `vintage_min`, `vintage_max` y `madurez_suficiente` (`max_mob >= 6`) para verificación inmediata de cobertura.
  - [`app/vistas/chat.py`](../../app/vistas/chat.py): `_es_followup_interpretacion` + `_ultimo_resultado_interpretable` enrutan automáticamente preguntas como *"qué significan estos datos"* al análisis numérico real de la última gráfica o tabla en **Resultados**.

- **Nuevas tools de archivos y reportes previos ([`src/skills/archivos_tools.py`](../../src/skills/archivos_tools.py)):**
  - `consultar_documentos_adjuntos`: busca en `rag_dinamico` (PDF/Word/imágenes subidos en chat) con filtro de distancia L2 para contrastar cifras contra DuckDB dentro del mismo turno.
  - `consultar_reportes_previos`: lista y lee en modo solo lectura dictámenes (`outputs/cases/`) y reportes (`outputs/reportes/`), bloqueando *path traversal* (`ErrorCode.SANDBOX_VIOLATION`).
  - Registradas en `TOOLS` / `TOOL_MAP` de [`src/agent/graph.py`](../../src/agent/graph.py) (12 tools en total) y cubiertas por [`tests/test_archivos_tools.py`](../../tests/test_archivos_tools.py).

## 3. Re-indexación Local Requerida
Cada vez que se modifiquen los `.md` en `data/politicas_internas/`, re-indexar ChromaDB con Ollama activo:

```powershell
uv run python -c "from src.skills.rag_tools import ingest_policies; print('Chunks indexados:', ingest_policies())"
```
