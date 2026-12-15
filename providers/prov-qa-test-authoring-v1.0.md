---
id: "prov-qa-test-authoring-v1.0"
name: "Provider: QA Test Authoring (BuiltInTool de Mother)"
description: "Proveedor de acción para inspeccionar el snapshot QA fijado, crear o actualizar tests con procedencia y hash verificables, y dejar un handoff ejecutable para QA Automation solo en overlay. Mother ofrece publicación PR tras revisión y confirmación humana."
version: "1.5.0"
status: "draft"
owner: "QA APB <arquitectura@portdebarcelona.cat>"
domain: "platform"
provider_type: "action"
access_mode: "read-write"
created_date: "2026-12-10"
review_date: "2026-12-10"
depends_on:
  - "prov-dotnet-test-runner-v1.0"  # Comparte el mismo contexto de ejecución AsyncLocal (DotnetTestRunnerExecutionContextAccessor) y el checkout ya preparado por Mother
  - "prov-github-v1.0"  # Lectura del repositorio bajo prueba (checkout ya fijado a SHA por el preflight de Mother)
---

# Provider: QA Test Authoring (BuiltInTool de Mother)

> ⚠️ **Borrador generado por IA** (APB AI Framework — `prov-qa-test-authoring-v1.0`) — pendiente validación humana. No distribuir sin revisión previa.

---

## Descripción

Este provider permite a `apb-agent-qa-test-author-v1.0` y `apb-agent-qa-test-author-v1.1` inspeccionar código y tests del snapshot
QA exacto, detectar candidatos, registrar tests/configuración/specs/scripts nuevos con su repo/ref/SHA
y ruta, y pasarlos a QA Automation para validación y ejecución aislada. La heurística de nombres solo
propone candidatos; el agente debe leer el código. Las configuraciones `.mother-qa.json`, specs E2E,
referencias de dependency manifests y scripts k6 faltantes se crean en el overlay cuando se pueden
derivar de evidencia real. Los artefactos conservan metadatos para selección posterior. **Durante la
ejecución no se modifica GitHub**; al completarse, Mother puede ofrecer una PR opcional de selección
múltiple, tras diff y confirmación explícita del usuario.

Antes de este provider, la capacidad de "crear tests automatizados" que `apb-agent-qa-auto-v1.0`
declaraba en su propósito no tenía ninguna herramienta real detrás — solo podía ejecutar tests ya
existentes (`qa_sandbox_runner`/`dotnet_test_runner`). Este provider es la primera herramienta de
escritura (acotada a artefactos descargables) de esa capacidad.

## Capacidades

| Acción | Descripción | Gate humano |
|--------|-------------|--------------|
| `list_untested_classes` | Lista candidatos por heurística de nombre dentro de los repositorios QA preparados por Mother | Ninguno — lectura del snapshot |
| `list_qa_source_files` | Busca por palabras las rutas exactas de controladores, vistas y scripts del snapshot | Ninguno — lectura del snapshot |
| `inspect_qa_snapshot` | Devuelve solo el SUT, por tramos si es largo, y paths/tamaños compactos de tests existentes; si la ruta no existe, propone las parecidas | Ninguno — rutas validadas por Mother |
| `inspect_qa_test_file` | Devuelve un único test candidato de hasta 128 KB ligado al SUT inspeccionado; bloquea secretos/PII o tamaño excesivo | Ninguno — path descubierto por Mother |
| `stage_new_test_file` | Valida y acumula un test nuevo dentro del proyecto de tests o scaffold autorizado | No publica ni escribe en GitHub |
| `stage_functional_e2e_spec` | Registra specs Playwright nuevos con IDs canónicos del plan y procedencia de código | No publica ni escribe en GitHub |
| `stage_updated_test_file` | Actualiza un test candidato existente tras inspección individual y coincidencia SHA-256 del original; el cambio se aplica solo al overlay | Revisión posterior; nunca modifica el snapshot |
| Staging de configuración QA | Valida manifests/specs/scripts QA en el overlay, conservando repo/ref/SHA/ruta; rechaza traversal y rutas fuera del snapshot | No publica ni escribe en GitHub |
| Handoff de ejecución | Entrega a QA Automation el conjunto validado asociado al snapshot para ejecutar en el runner aislado | No equivale a PASS; se exige evidencia real del runner |
| `publish_staged_tests` | Registra los ficheros generados como artefactos descargables con procedencia/ruta, y mejoras pendientes a tests existentes | No crea PR. Entregables puede ofrecer PR opcional tras diff/confirmación humana |

## Mecanismo real

**No es un servidor MCP** — es un conjunto de `BuiltInTool` de Mother (`list-untested-classes` /
`list-qa-source-files` / `inspect-qa-snapshot` / `inspect-qa-test-file` / `stage-new-test-file` / `stage-functional-e2e-spec` / `stage-updated-test-file` / `publish-staged-tests`, mismo patrón que `dotnet-test-runner`/
`qa-sandbox-runner`): métodos C# de una misma clase (`QaTestAuthoringTool`,
`Core.Agents/Integrations/QaTestAuthoringTool.cs` en Mother-Portal-IA-SDLC-APB) expuestos
directamente al agente. Lee el mismo contexto de ejecución `AsyncLocal`
(`DotnetTestRunnerExecutionContextAccessor`) que ya usa `prov-dotnet-test-runner-v1.0` — instalado por
el orquestador para cada tool-call, nunca un `execution_id`/`stepIndex` que proponga el modelo — y
reutiliza el checkout/los proyectos de test que Mother ya resolvió en el preflight (mismo mecanismo
que usa `apb-agent-qa-auto-v1.0`, sin repetir ninguna llamada a GitHub por su cuenta).

1. `list_untested_classes`: para cada repositorio preparado, enumera clases públicas de producción
   (`.cs` fuera de los directorios de proyectos de test) cuyo nombre no tiene un
   `{ClassName}Tests.cs` correspondiente bajo los proyectos de test ya descubiertos. Heurística
   deliberadamente simple en v1 — no mide cobertura real de línea (no existe hoy una API de
   cobertura por fichero/método en `ISonarClient`); puede incluir falsos positivos (DTOs sin lógica)
   o dejar huecos reales sin detectar.
2. `inspect_qa_snapshot` valida la ruta contra el SHA fijado y devuelve únicamente el contenido de ese
   SUT o vista (`.cs`, `.cshtml`, `.html`, `.js`, `.ts`), más un índice de paths/tamaños (sin contenido de tests) para evitar truncamiento de contexto.
3. `inspect_qa_test_file` lee un solo candidato por llamada, con límite 128 KB y redacción de secretos/PII.
   Mother vincula esa inspección al SUT y bloquea el staging si falta leer un test existente de nombre coincidente.
4. El staging conserva repo/ref/SHA y ruta. Los tests nuevos no colisionan con el snapshot. Un test
   existente se puede sustituir solo en el overlay, tras inspección individual y si coincide el SHA-256
   original. Configuración/scripts/specs también se aplican exclusivamente al overlay temporal.
   `stage_functional_e2e_spec` solo acepta `.spec.ts`/`.spec.js` bajo `e2e/` o `playwright/`, exige IDs
   del plan en los títulos y registra `CoveredTestCaseIds`; Mother agrega cada spec al manifiesto y ejecuta
   todos los paths declarados.
5. El handoff se vincula a la invocación de QA Automation por Mother; el LLM no propone rutas locales
   ni puede cambiar el SHA. Los runners ejecutan en contenedor aislado y generan evidencia auténtica.
6. `publish_staged_tests` registra los archivos como `ArtifactRecord` y documenta mejoras pendientes
   únicamente en tests existentes que no se actualizaron en este paso.

## Configuración

```json
{
  "provider_id": "prov-qa-test-authoring-v1.0",
  "type": "action",
  "mechanism": "builtin_tool",
  "builtin_tool_names": ["list-untested-classes", "list-qa-source-files", "inspect-qa-snapshot", "inspect-qa-test-file", "stage-new-test-file", "stage-functional-e2e-spec", "stage-updated-test-file", "publish-staged-tests"],
  "write_scope": "overlay temporal ligado al SHA autorizado + artefactos descargables de la ejecución Mother — nunca GitHub durante el workflow"
}
```

## Inputs

- `list_untested_classes`: ninguno — opera sobre el/los repositorio(s) QA ya preparados por Mother
  para la ejecución/paso actual.
- `list_qa_source_files`: palabras que debe contener la ruta + repo opcional; devuelve hasta 100 rutas exactas con su tamaño.
- `inspect_qa_snapshot`: ruta de producción relativa + repo opcional + `fromLine` opcional; devuelve el SUT y un índice compacto de paths/tamaños de tests, nunca su contenido. Si `source.nextLine` no es null, falta texto: repite la llamada con ese `fromLine`. `not_found` indica una ruta equivocada, no un fichero protegido.
- `inspect_qa_test_file`: source path inspeccionado + ruta de test candidato + repo opcional; devuelve un solo fichero exacto hasta 128 KB.
- `stage_updated_test_file`: SUT inspeccionado, ruta candidata leída, contenido completo, motivo y repo opcional; exige que el SHA-256 original siga coincidiendo con el snapshot.
- staging QA: repo, ref, SHA, ruta relativa, contenido completo y motivo; admite los formatos
  explícitamente permitidos por Mother para tests, specs y configuración/scripting QA.
- `stage_functional_e2e_spec`: ruta `.spec.ts`/`.spec.js`, contenido Playwright, fichero fuente inspeccionado,
  IDs canónicos cubiertos, motivo y repo opcional.
- `publish_staged_tests`: `pendingImprovementsSummary` (texto libre; mejoras en tests existentes que
  no se actualizaron — "ninguna" si no hay).

## Outputs

- `list_untested_classes`: lista en texto de candidatos `{repositorio}: {ruta relativa}`, o el motivo
  por el que no hay ninguno/no hay repositorio preparado.
- staging QA: confirmación de registro con procedencia/ruta/tipo o error explícito ante ruta inválida,
  colisión, snapshot incorrecto o formato no soportado — nunca falla en silencio.
- `publish_staged_tests`: resumen con el número de artefactos generados y sus IDs, mensaje recordando
  que Mother nunca los publica por su cuenta, y el resumen de mejoras pendientes documentadas. Si no
  hubo ficheros staged, devuelve estado vacío/no generado; no debe presentarse como publicación de tests.

## Dependencias

- `prov-dotnet-test-runner-v1.0` (mismo contexto de ejecución `AsyncLocal`, mismo mecanismo de
  atribución execution/step/agent, mismo checkout/proyectos de test ya descubiertos).
- `apb-agent-qa-test-author-v1.0` y `apb-agent-qa-test-author-v1.1` (se asigna según el workflow versionado).

## Restricciones

- No se escribe en GitHub en el workflow ni por iniciativa del agente. La opción posterior de PR se
  presenta en Entregables para todas las ejecuciones con ficheros generados y requiere selección,
  diff revisable y confirmación explícita; agrupa archivos en una PR por repo, no fusiona.
- `stage_new_test_file` nunca modifica ficheros existentes. `stage_updated_test_file` solo modifica
  tests inspeccionados con hash exacto, y únicamente dentro del overlay temporal; nunca el checkout original.
- `list_untested_classes` es una heurística por nombre, no una medición de cobertura — documentarlo
  explícitamente en cualquier informe que la use, nunca presentarla como lista exhaustiva.
- Solo formatos/extensiones QA permitidos por el runtime; los specs funcionales E2E deben declarar IDs del plan y las dependencias de testing no se inventan
  y el scaffold solo se crea cuando TFM/stack se pueden inferir con seguridad.
- Sin credenciales ni variables secretas en ningún fichero de test generado.

## Marcado IA obligatorio (POLICY_AI_USAGE §6)

El staging antepone automáticamente la cabecera `// [IA-GEN] Generado por APB AI Framework
(apb-agent-qa-test-author-v1.x) — pendiente revisión humana` cuando el contenido no la incluye ya.
El informe narrativo que el agente redacte (`qa-test-author-report.md`) debe llevar además el
marcado IA de documentos Markdown exigido por `AI_MARKING_STANDARD`.

## Ejemplo de Uso

```
Invocar: prov-qa-test-authoring-v1.0
Action: list_untested_classes
→ "Clases candidatas sin test correspondiente: apb-dmartin/APB.API.TRU: src/Repositories/CamionRepository.cs"

Action: stage_new_test_file
relativePath: "test/Repositories/CamionRepositoryTests.cs"
content: "public class CamionRepositoryTests { ... }"
rationale: "CamionRepository no tenía ningún test correspondiente"
→ "Fichero 'test/Repositories/CamionRepositoryTests.cs' registrado (842 caracteres)."

Action: publish_staged_tests
pendingImprovementsSummary: "ninguna"
→ "Mother generó 1 fichero(s) de test nuevo(s)... revísalos y, si procede, llévalos como PR al repo real."
```

## Historial de Cambios

| Versión | Fecha | Autor | Cambio |
|---|---|---|---|
| 1.2.0 | 2026-12-10 | APB AI Framework | Evita truncación al inspeccionar suites grandes: paths/tamaños en bloque y tests leídos uno por uno; Mother bloquea staging si no se inspeccionaron los tests de nombre coincidente. |
| 1.3.0 | 2026-12-13 | APB AI Framework | Añade actualización segura de tests existentes en el overlay tras inspección individual y verificación SHA-256 del original. |
| 1.5.0 | 2026-12-15 | APB AI Framework | Añade `list_qa_source_files`, lectura por tramos y rutas parecidas cuando la indicada no existe: sin ellas, el agente daba por ilegible el JavaScript de la pantalla y dejaba sus flujos E2E sin cubrir. |
| 1.4.0 | 2026-12-14 | APB AI Framework | Añade staging de specs Playwright funcionales con IDs del plan; acepta inspección de vistas/código UI y conserva los IDs para verificar el handoff. |
| 1.1.0 | 2026-12-10 | APB AI Framework | Amplía el contrato a lectura segura del snapshot y handoff tipado de tests/config/specs/scripts al runner aislado; conserva repo/ref/SHA/ruta; PR posterior opcional desde Entregables tras revisión y confirmación humana. |
| 1.0.0 | 2026-12-10 | Claude (Anthropic), a petición de Débora | Creación: primera herramienta de escritura (acotada a artefactos descargables) para la capacidad de "crear tests automatizados" que `apb-agent-qa-auto-v1.0` declaraba sin tenerla nunca implementada. |

---
*Registrado en APB AI Framework. Requiere revisión humana antes de aprobación.*
