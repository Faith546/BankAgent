# Contrato común de respuesta de tools (Issue 3)

Rama: `refactor/issue-3-contratos` · Línea base: `main` en `2dcb5aa`

## Qué cambió

Todas las tools que ve el LLM responden con el mismo sobre JSON, definido en
`src/skills/contracts.py`:

```json
{"status": "ok | empty | error", "data": {...} | null, "error": {...} | null}
```

| `status` | `data` | `error` | Cuándo |
|---|---|---|---|
| `ok` | objeto con el resultado | `null` | La consulta funcionó |
| `empty` | `null` | `{code: "NO_ROWS", message, ...}` | Filtros válidos que no devuelven filas |
| `error` | `null` | `{code, message, ...}` | Cualquier fallo |

Los campos de `data` conservan los nombres que ya existían (`cuentas_iniciales_mob0`,
`ncl_rate_pct`, `total_filas`, etc.), así que solo cambia dónde se leen: en `data`.

### Códigos de error (`ErrorCode`)

| Código | Quién lo emite | Campos extra |
|---|---|---|
| `INVALID_FILTER` | tools del cubo y gráfica | `param`, `valor_recibido`, `disponibles` o `rango_valido` |
| `INVALID_ARGUMENTS` | `_tools_node`, `safe_tool` | `details` (en `safe_tool`) |
| `UNPARSEABLE_ARGS` | `_tools_node` | |
| `INVALID_SQL` | `ejecutar_sql_select_seguro` | `sql_rechazado` |
| `DB_ERROR` | `ejecutar_sql_select_seguro` | `sql_intentado`, `instruccion` |
| `NO_ROWS` | tools del cubo (`status: empty`) | `filtros` |
| `RAG_UNAVAILABLE` | `consultar_politica_riesgo` | `aviso` |
| `UNKNOWN_TOOL` | `_tools_node` | `disponibles` |
| `REPEATED_CALL` | `_tools_node` | |
| `INTERNAL_ERROR` | `safe_tool`, `_tools_node` | `tool` |

### Reglas de diseño

- `@safe_tool` va debajo de `@tool(...)`: ninguna excepción llega al LLM sin estructura.
- `ok`, `empty` y `fail` son la única forma de construir una respuesta; no se arma JSON a mano.
- `parse_response(raw)` lee el sobre y devuelve `None` si el texto tiene otra forma.
  `_guardrail_node` lo usa para encontrar `sql_ejecutado` dentro de `data`.
- Los consumidores en Python (Streamlit) leen `json.loads(...)["data"]`.
- Errores de la gráfica por Kaleido ya no se meten en un texto: `png_status` es `ok`,
  `skipped` o `error`, y el detalle va en `png_error`. Es un éxito parcial (el JSON de Plotly sí
  se generó).

### Cambios de comportamiento

- `obtener_curva_maduracion` devuelve `empty` si no hay filas (antes, una curva vacía).
- `generar_grafica_portafolio` valida los filtros (antes dibujaba una gráfica vacía).
- Descripciones de todas las tools en inglés; las respuestas siguen en español.
- Prompt (`src/agent/prompts.py`):
  - Regla 1: no localizar números (punto decimal, sin punto de miles). Corrige `28.152` / `8,56`.
  - Regla 2: el filtro `MOB >= 6` solo se aplica si el usuario pide cohortes maduras o un MOB
    concreto. Antes empujaba al modelo a filtrar por madurez en preguntas que no lo pedían.
  - Regla 6: describe el sobre `status/data/error`.
  - Regla 10: `mob_min` solo bajo petición, y para rankear todos los valores de una dimensión
    se usa una sola consulta con `GROUP BY` en vez de una llamada por valor.

## Cómo se midió

`uv run python -m tests.smoke_test_agent --benchmark` con Ollama remoto por túnel SSH
(guía: `docs/guias/guia_servidor_remoto.md`). El benchmark ahora imprime también:

- **PROMPT FIJO:** caracteres del prompt de sistema y de los esquemas de las tools (~4 chars/token).
- **`tools=N err=N`** por caso: llamadas a tools y respuestas con `status: error`.
- **`strict=a/b`:** claves esperadas halladas. **SCORE ESTRICTO:** casos con todas las claves.
- **PASS** exige al menos una clave y `guardrail=True`. Desde la corrida `final2` la comparación
  ignora las comas de miles (`349,559,488.69` = `349559488.69`), lo que elimina el falso negativo
  de GD-04. Las corridas anteriores no son 100 % comparables en ese caso.
- En cada caso que falla imprime las tools pedidas con sus argumentos y los `guardrail_issues`.

## Resultados

Línea base (`2dcb5aa`, antes del refactor):

| Modelo | Corridas | Resultado | Fallos |
|---|---|---|---|
| `qwen3.5:9b` | 3 | 10/10, 10/10, 9/10 | GD-04 solo por formato sin comas |
| `qwen3.8:latest` (27.3B, Q4_K_M) | 2 | 8/10, 8/10 | GD-04 (`mob_min` agregado sin pedirse), GD-05 (guardrail) |

Tras migrar cubo y políticas (`d38932d`):

| Modelo | Corridas | Resultado | Notas |
|---|---|---|---|
| `qwen3.5:9b` | 3 | 10/10 ×3 | Menos llamadas en GD-06, 07, 09; una más en GD-10; ctx +2 % a +9 % (GD-10 +16 %) |
| `qwen3.8:latest` | 2 | 8/10 ×2 | Mismos fallos; ctx +~93 tokens |

Hallazgo: en GD-09 el 9B dejó de citar `-5.57` y el caso siguió en PASS (criterio laxo). Por eso se
añadió el criterio `strict`.

Iteraciones del prompt tras el paso 4 (hash `b46ea48`):

| Prompt | 9B | 27B | Qué pasó |
|---|---|---|---|
| `b46ea48` (regla 10 nueva) | 9, 10, 10 | 7, 8 | GD-04 del 27B seguía fallando: escribía su propio SQL con `MOB >= 6` por la regla 2; GD-09 fallaba por cifra derivada (`-15.0`); formato `28.152` |
| + reglas 1 y 2 | 9, 9, 9 | 9 (10 con PASS sin comas), 10 | El 27B mejora. El 9B falla GD-06 siempre: consulta 5 de 12 canales con una llamada por canal |
| + `GROUP BY` en regla 10 | 10, 10 | 10 | GD-06 pasa con una sola consulta SQL |

Resultado final (prompt actual, hash `<COMPLETAR>`):

| Modelo | Corridas | Resultado | Estricto | Tool calls | Errores de tool |
|---|---|---|---|---|---|
| `qwen3.5:9b` | 2 | 10/10, 10/10 | 10/10, 10/10 | 18 por corrida | 0 |
| `qwen3.8:latest` | 1 | 10/10 | 9/10 (GD-08) | 18 | 0 |

- Prompt fijo: ~3,156 tokens (5,787 chars de prompt de sistema + 6,839 de esquemas de tools).
  Antes del paso 4 eran ~3,036 y el sobre `status/data/error` añade unos 90 tokens por respuesta.
- `strict` en GD-08 es 1/3 en el 27B porque sus claves incluyen cifras que el modelo no tiene por
  qué citar; el caso pasa por `Suspender`.
- Entre corridas hubo variación en el 9B con prompts anteriores (GD-06, GD-09); con el prompt
  actual las dos corridas fueron idénticas. Conviene repetir el benchmark si se cambia el prompt
  o el modelo.

## Pendiente fuera de esta issue

- Variación del 9B entre corridas con temperatura 0 (GD-06, GD-09 con prompts anteriores): sin
  causa confirmada.
- Revisar las claves esperadas de GD-08 en `golden_dataset.json` (el `strict` pide cifras que la
  respuesta no necesita citar).
- Los cambios de prompt se validaron solo con el Golden Dataset (10 casos); cualquier ajuste
  futuro debe volver a correr 9B y 27B.
