# Glosario Oficial del Portafolio de Tarjetas — Banamex

## 1. Estructura del Cubo (`v_cubo_metricas`)
El cubo analítico de Banamex contiene cohortes agregadas de originación de tarjetas de crédito (`VINTAGE` de `202401` a `202609`, madurez `MOB` de `0` a `32`, `64,245` cohortes y `1,089,833` filas). No existen datos personales de clientes individuales (sin PII).

## 2. Dimensiones de Segmentación
* **`VINTAGE` (Cosecha):** Mes de apertura de las tarjetas en formato `YYYYMM` (ej. `202403` = marzo 2024).
* **`MOB` (Months on Book):** Meses de antigüedad de la cosecha desde su apertura (`MOB 0` = mes de apertura; `MOB >= 6` = cohortes maduras).
* **`CHANNEL`:** Canal de originación (`Aeropuerto`, `Affinity`, `Beyond/Prestige`, `Branch`, `Costco`, `F2F`, `Home Depot`, `Internet`, `One Click`, `Others`, `TMK`, `Turismo`).
* **`PRODUCT`:** Producto de tarjeta sin acentos (`Affinity`, `Beyond`, `Clasica`, `Conquista`, `Costco`, `Descubre`, `Explora`, `Home Depot`, `Joy`, `Oro`, `Platinum`, `Teleton`).
* **`AGE_TAG`:** Rango de edad al originar (`01| Young < 25`, `02| Young 25-30`, `03| Mature >30`).
* **`STRATEGY` y `SCORE_TAG`:** Estrategia y banda de score. Nunca deben mezclarse las dos escalas distintas: `Recalibration / r.Reca champ` (`<130` a `190+`) frente a `DARIA 1.6 / 2.0` (`a.<=154` a `i.205+`).

## 3. Métricas Financieras y Fórmulas Exactas
* **Volumen inicial (`MOB = 0` únicamente):** `ACCOUNTS` (tarjetas abiertas) y `CREDITLINESAMTS` (líneas iniciales). Nunca se suman entre distintos `MOB`.
* **Saldo vigente:** `ENRACCTS` (cuentas con saldo) y `ENRAMTS` (saldo promedio vigente, denominador de las tasas).
* **Morosidad temprana (`OVER30_RATE_PCT`):** `SUM(OVER30AMTS) / SUM(ENRAMTS) * 100`. Límite de apetito: `25.0%` en `MOB >= 6`.
* **Pérdida neta (`NCL_RATE_PCT`):** `SUM(NCLAMTS) / SUM(ENRAMTS) * 100`, donde `NCLAMTS = GCLAMTS - RECOVERYAMTS`. Límite de apetito: `15.0%` en `MOB >= 6` (`12%–15%` vigilancia).
* **Eficiencia de cobranza (`RECOVERY_RATE_PCT`):** `SUM(RECOVERYAMTS) / SUM(GCLAMTS) * 100`. Mínimo esperado: `40.0%`.
* **Rentabilidad (`NET_PROFIT` y `NET_ROA_PCT`):** `NET_PROFIT = REVENUE - NCLAMTS - EXPENSES_TOTAL`, donde `EXPENSES_TOTAL = EXPENSES_ACQ + EXPENSES_ECM_VAR + EXPENSES_ECM_FIX` (`EXPENSES_ACQ` solo ocurre en `MOB = 0`). `NET_ROA_PCT = SUM(NET_PROFIT) / SUM(ENRAMTS) * 100`.
* **Payback de adquisición:** Primer `MOB` en el que la utilidad neta acumulada desde `MOB = 0` supera el costo inicial de adquisición y pasa a positiva; si excede `MOB 18`, requiere revisión del canal.

## 4. Reglas Metodológicas Obligatorias
* **Razón de sumas ponderada:** Toda tasa agregada se calcula dividiendo sumas (`SUM / SUM`), nunca promediando tasas con `AVG(ratio)`.
* **Igualdad de madurez (`mob_comparable`):** Al comparar cosechas de distintos años (ej. 2024 vs. 2025), siempre se corta al máximo `MOB` que alcanzó la cosecha más joven para evitar sesgo de madurez.
* **Trampa `MOB = 0`:** En el mes de apertura la pérdida y la morosidad son siempre `0`; nunca se usa `MOB = 0` para evaluar riesgo ni emitir dictámenes de suspensión.

## 5. Diccionario Oficial Completo de las 22 Variables (Banamex)
Definiciones oficiales basadas en `Base Cards para TEC - Diccionario de Variables.xlsx`:

### Dimensiones de Identificación y Segmentación (8 variables)
1. **`VINTAGE`** (`202401` a `202609`): Mes y año de *Booking* (apertura de cuentas) en formato `AAAAMM`.
2. **`STRATEGY`**: Estrategia de originación vigente al momento del *Booking*:
   - `202401`–`202405`: `14.Recalibration 1.0` (100%).
   - `202406`–`202507`: `15.Recalibration 2.0` (100%).
   - `202508`–`202510`: `r.Reca champ` (100%).
   - `202511`–`202607`: 70% `r.Reca champ` (Champion) / 30% `DARIA 1.6` (Challenger).
   - `202608`–`202609`: 50% `r.Reca champ` (Champion) / 50% `DARIA 2.0` (Challenger).
3. **`STRATEGY_SEGMENT`**: Subsegmento de *Booking* dentro de cada estrategia (valores exactos presentes en `v_cubo_metricas`):
   - En `14.Recalibration 1.0`, `15.Recalibration 2.0` y `r.Reca champ` (7 segmentos): `Brands-NonPayroll-OffUs&LE`, `Brands-NonPayroll-OnUs`, `Brands-Payroll-OffUs&LE`, `Brands-Payroll-OnUs`, `Costco`, `HomeDepot & Affinity`, `Priority & Affluent`.
   - En `DARIA 1.6` y `DARIA 2.0` (hasta 12 segmentos en la base): `AAC Off Us Non-Payroll`, `AAC Off Us Payroll`, `AAC On Us`, `Affinity`, `Affluent`, `Home Depot - LE` (solo en `DARIA 1.6`), `LE Commun. & NTR`, `LE Inq Only & No Hit`, `LE Thin`, `Priority Qualified`, `Young 25-30`, `Young < 25`.
   - Siglas frecuentes en `STRATEGY_SEGMENT`: `OnUs` (cliente ya existente del banco), `OffUs` (cliente externo nuevo al banco), `Payroll` (con nómina en el banco), `NonPayroll` (sin nómina), `LE` (*Limited Experience* / poca historia crediticia), `NTR` (*New to Risk* / sin experiencia previa), `Inq Only & No Hit` (solo consultas o sin expediente en buró), `Thin` (expediente delgado en buró).
4. **`PRODUCT`**: Producto de tarjeta de crédito (12 valores sin acentos: `Affinity`, `Beyond`, `Clasica`, `Conquista`, `Costco`, `Descubre`, `Explora`, `Home Depot`, `Joy`, `Oro`, `Platinum`, `Teleton`).
5. **`CHANNEL`**: Canal de originación de la tarjeta (12 valores: `Aeropuerto`, `Affinity`, `Beyond/Prestige`, `Branch`, `Costco`, `F2F`, `Home Depot`, `Internet`, `One Click`, `Others`, `TMK`, `Turismo`).
6. **`AGE_TAG`**: Rango de edad del cliente al momento del *Booking* (`01| Young < 25`, `02| Young 25-30`, `03| Mature >30`).
7. **`SCORE_TAG`**: Rango de score crediticio al originar. Tiene dos escalas incompatibles entre sí:
   - `Recalibration / r.Reca champ`: `<130`, `130-140`, `141-150`, `151-160`, `161-170`, `171-180`, `181-190`, `190+`.
   - `DARIA 1.6 / 2.0`: `a.<=154` hasta `i.205+`.
8. **`MOB`** (`0` a `32`): Mes de *performance* relativo al `VINTAGE` (`MOB 0` = mes de apertura). Las cosechas más antiguas (`202401`) tienen `MOB 0..32`, mientras que las más recientes tienen menos historia (`202607`: `0..2`, `202608`: `0..1`, `202609`: solo `0`).

### Métricas de Volumen, Saldo, Riesgo y Rentabilidad (14 variables)
9. **`ACCOUNTS`**: Número de cuentas nuevas originadas (*Booking*). Solo tiene valor en `MOB = 0`.
10. **`CREDITLINESAMTS`**: Suma de las líneas de crédito iniciales otorgadas en el *Booking* (en MXN). Solo tiene valor en `MOB = 0`.
11. **`ENRACCTS`**: Número de cuentas vigentes con saldo (*Ending Net Receivables Accounts*) en el `MOB` correspondiente.
12. **`ENRAMTS`**: Saldo promedio vigente (*Ending Net Receivables Amount*, en MXN) de las cuentas activas en el `MOB` correspondiente. Es el denominador oficial para calcular tasas (`OVER30_RATE_PCT`, `NCL_RATE_PCT`, `NET_ROA_PCT`).
13. **`OVER30ACCTS`**: Número de cuentas que se encuentran en mora de 30 o más días (*Over 30 days past due*) en ese `MOB`.
14. **`OVER30AMTS`**: Saldo (en MXN) de las cuentas que se encuentran en mora de 30 o más días en ese `MOB`.
15. **`GCLAMTS`**: Pérdida bruta (*Gross Credit Losses*, en MXN) de cuentas castigadas antes de recuperaciones.
16. **`RECOVERYAMTS`**: Monto recuperado por cobranza (en MXN) sobre cuentas previamente castigadas.
17. **`NCLAMTS`**: Pérdida neta (*Net Credit Losses*, en MXN). Se calcula exactamente como `NCLAMTS = GCLAMTS - RECOVERYAMTS`.
18. **`REVENUE`**: Ingresos totales generados por las cuentas de la cohorte en ese `MOB` (intereses, comisiones, anualidades e intercambio, en MXN). Aplica a todas las cuentas vigentes de la cohorte (no solo a cuentas en Over30).
19. **`EXPENSES_ACQ`**: Costo de adquisición de las cuentas (comisiones de venta, emisión, *onboarding*, en MXN). Ocurre únicamente en `MOB = 0` (`= 0` para `MOB > 0`).
20. **`EXPENSES_ECM_VAR`**: Gastos variables de administración de cuentas existentes (*Existing Customer Management*, en MXN) en ese `MOB`.
21. **`EXPENSES_ECM_FIX`**: Gastos fijos asignados de administración de cuentas existentes (*Existing Customer Management*, en MXN) en ese `MOB`.
22. **`EXPENSES_TOTAL`**: Gastos totales de la cohorte en ese `MOB` (en MXN), equivalente a `EXPENSES_ACQ + EXPENSES_ECM_VAR + EXPENSES_ECM_FIX`. Aplica a todas las cuentas de la cohorte.

## 6. Siglas de Canales y Fronteras del Dataset
* **Siglas de canales (`CHANNEL`):**
  * **`F2F` (Face-to-Face):** Fuerza de ventas presencial / promotores en campo o puntos de venta externos.
  * **`TMK` (Telemarketing):** Colocación telefónica saliente o entrante mediante call center.
  * **`Branch`:** Sucursales físicas bancarias de Banamex.
  * **`One Click`:** Oferta digital preaprobada con contratación en un solo clic desde banca móvil o en línea.
  * **`Internet`:** Solicitud digital abierta vía portal web.
  * **`Costco` / `Home Depot` / `Affinity`:** Canales de tarjetas co-emitidas o alianzas comerciales.
  * **`Aeropuerto` / `Turismo` / `Beyond/Prestige`:** Puntos de venta especializados y segmentos patrimoniales/viajeros.
* **Moneda:** Todos los montos monetarios (`CREDITLINESAMTS`, `ENRAMTS`, `OVER30AMTS`, `GCLAMTS`, `NCLAMTS`, `RECOVERYAMTS`, `REVENUE`, `EXPENSES_*`, `NET_PROFIT`) están expresados en **pesos mexicanos (MXN)**.
* **Fronteras temporales y de cobertura:**
  * Es un cubo histórico cerrado con corte en **`VINTAGE 202609`**; **no** tiene conexión a datos en tiempo real ni fechas posteriores a septiembre de 2026.
  * Las cosechas recientes de 2026 (`202604` a `202609`) **todavía no alcanzan `MOB 6`** (madurez mínima para dictamen de riesgo) ni **`MOB 18`** (horizonte de payback), por lo que no se debe emitir un dictamen de suspensión sobre ellas por falta de madurez.
  * No contiene información a nivel cliente individual (ni nombre, RFC, CURP, teléfono ni número de tarjeta).

## 7. Conceptos Estadísticos y Metodología de las Herramientas Analíticas
* **Descomposición de Variación (Efecto Tasa vs. Efecto Mezcla / Kitagawa):** Cuando una tasa global (ej. `NCL_RATE_PCT`) cambia entre dos periodos (2024 vs. 2025), la herramienta `descomponer_variacion` separa el cambio total en puntos porcentuales (`pp`) en dos componentes:
  * **Efecto Tasa (*Rate Effect*):** Mide cuánto empeoró o mejoró el riesgo intrínseco dentro de cada segmento (canal, producto, score o edad) manteniendo constante su participación de saldo.
  * **Efecto Mezcla (*Mix Effect*):** Mide cuánto cambió la tasa global porque creció o disminuyó el peso de segmentos más riesgosos o más sanos, aun si su tasa interna no hubiera cambiado.
  * **Término de interacción:** Diferencia residual por cambios simultáneos en tasa y peso.
* **Perfil Estadístico de un Segmento (`perfil_estadistico_segmento`):** Evalúa la estabilidad de una tasa entre cosechas (`VINTAGE`) usando:
  * **Mediana y Media:** Nivel típico de la tasa a través de las cosechas.
  * **IQR (Rango Intercuartílico, `P75 - P25`):** Dispersión robusta frente a valores atípicos (*outliers*).
  * **Desviación estándar y Coeficiente de Variación (`CV`):** Miden qué tan volátil es un segmento entre cosechas; un `CV` alto indica desempeño inestable.
* **Comparación en Igualdad de Madurez (`mob_comparable`):** En `comparar_periodos_tendencia` y `descomponer_variacion`, ambas cosechas o periodos se truncan al `MOB` máximo que alcanzó el periodo más reciente para evitar comparar una cosecha vieja (ej. `MOB 24`) contra una joven (ej. `MOB 6`).
* **Payback de Adquisición (`calcular_payback_adquisicion`):** Calcula la utilidad neta acumulada desde `MOB = 0` (donde impacta `EXPENSES_ACQ`). El `MOB` de *payback* es el primer mes en que esa utilidad acumulada cruza a terreno positivo (`>= 0`). Si supera `MOB 18`, activa revisión del canal conforme al Manual de Apetito de Riesgo.
