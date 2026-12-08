---
id: "prov-qa-sandbox-runner-v1.0"
name: "Provider: QA Sandbox Runner (BuiltInTool de Mother)"
description: "Proveedor de acción que ejecuta una suite declarada en el manifiesto .mother-qa.json del repositorio bajo prueba (unit, integration, e2e, accessibility, performance o security) dentro de un runner aislado por Docker, y registra la evidencia con su artefacto real verificable. Es el puente que conecta el manifiesto con el aislamiento real: sin él, el dispatcher de Mother solo era alcanzable desde sus propios tests."
version: "1.0.0"
status: "draft"
owner: "QA APB <arquitectura@portdebarcelona.cat>"
domain: "platform"
provider_type: "action"
access_mode: "read-write"
created_date: "2026-12-08"
review_date: "2026-12-08"
depends_on:
  - "prov-dotnet-test-runner-v1.0"  # Comparte el mismo contexto de ejecución AsyncLocal (DotnetTestRunnerExecutionContextAccessor)
  - "prov-azure-qa-runtime-v1.0"  # Mismo contrato de evidencia/aislamiento; este provider es el equivalente LOCAL por Docker, Azure sigue pendiente de despliegue
---

# Provider: QA Sandbox Runner (BuiltInTool de Mother)

> ⚠️ **Borrador generado por IA** (APB AI Framework — `prov-qa-sandbox-runner-v1.0`) — pendiente validación humana. No distribuir sin revisión previa.

---

## Descripción

Ejecuta una suite (`unit`, `integration`, `e2e`, `accessibility`, `performance` o `security`) del
manifiesto declarativo [`.mother-qa.json`](../docs/qa/EJECUCION_LOCAL.md#manifiesto-declarativo-mother-qajson)
del repositorio bajo prueba dentro de un **runner aislado por Docker** — ningún código descargado de
GitHub se ejecuta en el host de Mother. El contenedor se selecciona y configura según la suite (imagen
`.NET` para unit/integration, `Playwright`+`axe-core` para e2e/accessibility, `k6` para performance,
`security` con `sonar-scanner` contra el Sonar corporativo + auditoría de dependencias + `gitleaks`), con
red/CPU/memoria/PIDs/capabilities acotados **por Mother**, nunca por el manifiesto del repo bajo prueba.
Al terminar, registra como artefacto el resultado real (TRX/JSON) que dejó el contenedor en su volumen de
salida — nunca un resumen inventado. Un resultado `Passed` sin artefacto que lo respalde se reclasifica a
`NoResults`; un `Failed` se mantiene aunque no haya artefacto, porque el propio código de salida ya es
evidencia del fallo.

Antes de este provider, `QaSuiteDispatcher` (el componente que de verdad conecta manifiesto→runner→evidencia)
y `QaSuiteEvidenceBuilder` solo eran alcanzables desde los tests unitarios de Mother: ningún agente real
podía invocarlos durante una ejecución. Este provider es exactamente ese puente.

## Capacidades

| Acción | Descripción | Gate humano |
|--------|-------------|--------------|
| `run_suite` | Ejecuta una suite del manifiesto en su runner aislado Docker y asocia la evidencia a la ejecución QA actual | `plan_and_execute` explícito; solo contra el checkout fijado a SHA ya autorizado por Mother, nunca contra producción |

## Mecanismo real

**No es un servidor MCP** — es un `BuiltInTool` de Mother (`qa-sandbox-runner`, mismo patrón que
`dotnet-test-runner`/`playwright-smoke`): una función C# (`QaSandboxSuiteRunnerTool.RunSuiteAsync`)
expuesta directamente al agente. Lee el mismo contexto de ejecución `AsyncLocal` que ya usa
`prov-dotnet-test-runner-v1.0` (instalado por el orquestador para cada tool-call, nunca un
`execution_id` que proponga el modelo), valida que la invocación viene de un agente QA en
`qa_mode=plan_and_execute`, que la suite pedida está entre las `test_types` solicitados en esta
ejecución, y resuelve a qué repositorio corresponde (pide desambiguar si hay varios). Delega en
`QaSuiteDispatcher.RunSuiteAsync`, que:

1. Comprueba que el repositorio declara esa suite en su `.mother-qa.json` — si no, `not_run` explícito.
2. Comprueba que hay una imagen Docker configurada para esa categoría — si no, `blocked` explícito
   (nunca se afirma PASS por omisión).
3. Si la suite requiere autenticarse en la app bajo prueba (`requiresAuthentication` en el manifiesto)
   y no hay credencial de prueba configurada, queda `blocked` pidiendo que se introduzca directamente en
   el target levantado para la ejecución — Mother nunca la recibe ni la almacena.
4. Para `e2e`/`accessibility`, resuelve si la versión de Playwright que declara el repo en su
   `package.json` coincide con la imagen por defecto; si no, construye (o reutiliza) una imagen dedicada
   a esa versión.
5. Ejecuta `docker run` con los límites de aislamiento fijados por Mother y captura stdout/stderr/exit
   code y el artefacto real de salida.

El resultado se normaliza siempre a `Passed`/`Failed`/`Blocked`/`NotRun` — nunca se omite una suite en
silencio ni se presenta una plantilla como si fuese ejecución.

## Configuración

```json
{
  "provider_id": "prov-qa-sandbox-runner-v1.0",
  "type": "action",
  "mechanism": "builtin_tool",
  "builtin_tool_name": "qa-sandbox-runner",
  "images_by_suite": "<Integrations:QaSandbox:Images en Mother — vacío = cada suite queda Blocked, nunca deshabilita el tool>",
  "write_scope": "volumen de salida temporal del contenedor + evidence artifacts on the current Mother execution"
}
```

## Inputs

- `suite`: categoría exacta del input `test_types` de la ejecución (`unit`, `integration`, `e2e`,
  `accessibility`, `performance` o `security`).
- `repository` (opcional): `owner/repo` del repositorio QA preparado por Mother; obligatorio solo si la
  ejecución incluye más de uno.

## Outputs

- `QaRunnerEvidence` estructurada: suite, estado, repositorio/ref/commit, timestamps, código de salida,
  contadores (`total/passed/failed/skipped` para unit/integration vía TRX real) y referencia al artefacto.
- Artefacto real (TRX para unit/integration — reclasificado desde sus propios contadores, no solo desde
  el exit code del contenedor —, JSON para accessibility/performance/security, primer informe de texto
  legible para e2e).
- Si falta imagen, entrada de manifiesto o credencial: mensaje `Blocked`/`NotRun` explícito con la causa
  concreta, nunca un resultado simulado.

## Dependencias

- `prov-dotnet-test-runner-v1.0` (mismo contexto de ejecución `AsyncLocal`, mismo mecanismo de atribución
  execution/step/agent).
- `apb-qa-test-auto-v1.0` (ejecución de la suite generada/seleccionada).
- `apb-sub-qa-unit-v1.0` / `apb-sub-qa-e2e-v1.0` / `apb-sub-qa-security-v1.0` / `apb-sub-qa-performance-v1.0`
  (subagentes que delegan la ejecución de su categoría en este provider).

## Restricciones

- Solo ejecuta la suite exacta declarada en `.mother-qa.json` — nunca un comando arbitrario ni argumentos
  libres del agente; el manifiesto del repo bajo prueba es solo datos, nunca comandos.
- Los límites de aislamiento (red, CPU, memoria, PIDs, capabilities) los fija Mother, nunca el repo bajo
  prueba ni el agente.
- No sustituye a CI/CD — es validación asistida dentro de una ejecución de agente, no gate de despliegue.
- El resultado es evidencia de ejecución, no aprobación de release; Sonar/Quality Gate es una señal distinta.
- La suite que requiera login en la app bajo prueba queda `Blocked` explícitamente hasta que el usuario
  introduzca la credencial directamente en el target — nunca se adivina ni se genera una credencial.
- No incluye despliegue a Azure: ver `prov-azure-qa-runtime-v1.0` para el perfil cloud, pendiente de
  decisión de infraestructura. Las imágenes que construye este provider solo existen en el Docker local de
  la máquina de Mother hasta que exista push a un Azure Container Registry.

## Marcado IA obligatorio (POLICY_AI_USAGE §6)

El artefacto real (TRX/JSON) es evidencia originada por el runner aislado, no texto generado por IA.
Mother lo asocia al execution ID/agente del contexto de tool-call; el informe narrativo que QA Automation
redacte a partir de él sí debe llevar el marcado IA correspondiente. No exponer tokens, credenciales ni
variables secretas en los artefactos.

## Ejemplo de Uso

```
Invocar: prov-qa-sandbox-runner-v1.0
Action: run_suite
Suite: "unit"
Repository: "apb-dmartin/APB.API.TRU"
→ { suite: "unit", status: "Failed", total: 42, passed: 40, failed: 2, skipped: 0,
    trxArtifactId: "a1b2c3d4...", message: "Suite 'unit' finalizó con código 1..." }
```

## Historial de Cambios

| Versión | Fecha | Autor | Cambio |
|---|---|---|---|
| 1.0.0 | 2026-12-08 | Claude (Anthropic), a petición de Débora | Creación: cierra el hueco detectado en la sesión P-87 "Conecta" — `QaSuiteDispatcher`/`QaSuiteEvidenceBuilder` existían y estaban probados, pero ningún agente real podía invocarlos. |

---
*Registrado en APB AI Framework. Requiere revisión humana antes de aprobación.*
