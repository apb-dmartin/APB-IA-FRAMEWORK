# SCHEMA.md — Esquema de Metadatos del APB AI Framework

> ⚠️ **Borrador actualizado por IA** (APB AI Framework — `apb-agent-qa-auto-v1.0`) — pendiente validación humana. No distribuir sin revisión previa.

> **ID:** `apb-schema-v1.0`
> **Versión:** 1.3.0
> **Estado:** draft
> **Propietario:** Arquitectura APB
> **Fecha:** 2026-12-06

---

## 1. Principio

Todo componente del framework (skill, agent, subagent, workflow, provider, wrapper, adapter)
declara sus metadatos en un bloque **YAML frontmatter** al inicio del archivo, delimitado por
`---`. Este es el **único** formato válido. No se admiten metadatos en texto markdown libre
(p. ej. `> **ID:** ...`) ni en tablas markdown como sustituto del frontmatter.

```yaml
---
id: "apb-dev-code-review-v1.0"
name: "Code Review"
...
---

# Cuerpo del documento en Markdown
```

Razón: el frontmatter YAML es parseable de forma fiable por herramientas (validador, generador
de catálogo, CI), interopera con el estándar usado por Anthropic Skills, OpenSpec y la mayoría
de sistemas documento+metadatos, y es el formato que ya usan los componentes mejor gobernados
de este repositorio.

---

## 2. Campos comunes (obligatorios en los 7 tipos)

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | string | Identificador único. Debe coincidir exactamente con el nombre de archivo (sin extensión). Formato según tipo (sección 4). |
| `name` | string | Nombre legible, corto. |
| `description` | string | 1–3 frases. Qué hace y cuándo usarlo. |
| `version` | string | Semántico: `1.0.0`, `1.0.0-draft`. |
| `status` | enum | Uno de: `draft`, `candidate`, `under_review`, `approved`, `deprecated`, `retired`, `watchlist`, `rejected` (ver `GOVERNANCE.md` §1). |
| `owner` | string | Nombre + email del responsable. |
| `domain` | string | Dominio funcional (ver `DOMAIN_REGISTRY.md`). |
| `created_date` | string (`YYYY-MM-DD`) | Fecha de creación. |
| `review_date` | string (`YYYY-MM-DD`) | Fecha de última revisión. |

## 3. Campos específicos por tipo

### 3.1 Skill (`apb-owned` y `third_party`)
| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `autonomy_level` | int (0–4) | Sí | Ver `SYSTEM.md` §5. |
| `inputs` | list | Sí | Definidos en el cuerpo si la lista es compleja; al menos referenciados aquí por nombre. |
| `outputs` | list | Sí | Idem. |
| `consumed_by` | list[string] | No | IDs de agentes que la usan. |
| `depends_on` | list[string] | No | IDs de otras skills/providers/wrappers. |
| `source_repo` | string (URL) | Solo `third_party` | Repositorio de origen. |
| `source_license` | string | Solo `third_party` | Licencia del origen. |
| `source_commit` | string | Solo `third_party` | Commit o tag **real**, nunca `HEAD`. Si no se dispone de acceso para verificar el SHA exacto, usar `"unverified"` y declarar `verified_date` con la fecha de la última revisión manual del contenido (ver convención en GOVERNANCE.md §4.2). |
| `verified_date` | string (`YYYY-MM-DD`) | Solo `third_party`, cuando `source_commit: "unverified"` | Fecha en que se revisó manualmente que el contenido sigue vigente respecto al repo de origen. Debe refinarse a un SHA real con `git ls-remote` o `git log -1` en cuanto se disponga de acceso de red al repositorio. |

### 3.2 Agent
| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `autonomy_level` | int (0–4) | Sí | |
| `skills` | list[string] | Sí | IDs de skills disponibles. |
| `subagents` | list[string] | No | IDs de subagentes que puede invocar. |
| `runtime` | list[string] | Sí | Subconjunto de `["copilot", "claude"]`. |
| `human_review_points` | list[string] | Sí | Fases con validación humana obligatoria. |
| `max_duration_minutes` | int | **Sí si `autonomy_level >= 2`** | Duración máxima esperada de una ejecución antes de requerir intervención/aborto (timeout policy, ver `SYSTEM.md` §5.1). |

**Consulta al APB Domain Catalog (check #36).** Todo agente o subagente que lea el catálogo de dominios
(`apb-domain-catalog`, `domain-catalog/`, `DOMAINS.md`) debe incluir en su cuerpo la regla **«ESTADO DEL
CATÁLOGO»**: solo `status: approved` es estable; lo `proposed`/`under_review` sirve para no duplicar, pero se
cita siempre con su estado y nunca se presenta como «ya existe» ni se usa como evidencia. Decisión de Débora,
2026-12-17, tras fusionar bounded contexts en `proposed` (APB-DOMAIN-CATALOG#2).

### 3.3 Subagent
| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `parent_agent` | string | Sí | ID del agente que lo especializa. |
| `specialty` | string | Sí | Tecnología o contexto concreto (.NET, Django, Azure...). |
| `skills` | list[string] | Condicional | IDs de skills que usa. **Obligatorio si el Prompt de Sistema del subagente invoca alguna** — si no invoca ninguna, se omite el campo. |
| `depends_on` | list[string] | Condicional | IDs de providers (o skills) de los que depende (contexto corporativo, telemetría, etc.). Misma condición que `skills`. |
| `max_duration_minutes` | int | **Sí si `autonomy_level >= 2`** | Misma regla que en Agent — ver `SYSTEM.md` §5.1. |

> **Regla de cierre (añadida 2026-07-06, formalización a petición de Débora):**
> ningún subagente puede nombrar una skill o provider real por su ID en el
> Prompt de Sistema sin declararlo en `skills:`/`depends_on:`. Antes de esta
> versión, `skills`/`depends_on` eran una convención informal en subagentes
> (sin respaldo en este schema); una auditoría (2026-07-06) encontró 2
> subagentes que usaban una skill/provider real sin declararla porque el campo
> no era obligatorio ni verificado. `validate_repo.py` check #28 hace cumplir
> esta regla automáticamente en cada validación — ver también check #27 para
> el caso específico de `PROCEDURE_*` nombrados sin ruta literal.

### 3.4 Workflow
| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `autonomy_level` | int (0–4) | Sí | |
| `agents` | list[string] | Sí | IDs de agentes orquestados, en orden. **Es el orden real de ejecución en Mother**: debe coincidir con la tabla «Agentes Participantes» del cuerpo (check #31). |
| `human_checkpoints` | list[string \| object] | Sí | Puntos de control humano **por agente**: cada entrada es el id de un agente de `agents:` tras cuya salida se para a aprobar (forma corta), o un objeto `{agent, description, approver_group}` (forma estructurada, recomendada): `description` dice qué se aprueba (se muestra en la tarjeta de aprobación de Mother) y `approver_group` qué grupo de Mother debe aprobarlo. Las frases en prosa que no nombran un agente **no se ejecutan** (Mother las ignora con aviso; check #30 del validador). Puede ser `[]`. |
| `approval_mode` | enum | No | Modo de aprobación propio del workflow en Mother: `checkpoints` (solo tras los agentes de `human_checkpoints`), `declared` (además, tras agentes con autonomía supervisada), `after_each_agent`, `artifact_only` (solo aprobación de entregables) o `none`. Sin declarar: el modo global de Mother (`Orchestration:DefaultApprovalMode`). Decisión H3, 2026-12-15: «por workflow (estructurado)». |
| `external_approvals` | list[string] | No | Aprobaciones que ocurren **fuera** de Mother (Mesa de Contratación, firma digital, cierre formal por un rol humano...). Solo documentación: Mother no las pide ni las bloquea. |
| `agent_dependencies` | map[string, string] | No | De qué otro(s) agente(s) depende cada agente (IDs separados por coma). Sin declarar, cada agente depende solo del anterior en `agents:` (secuencia lineal, comportamiento histórico). Varios agentes con la misma dependencia se ejecutan en **paralelo** (fan-out/fan-in real en Mother, vía `Microsoft.Agents.AI.Workflows`); un agente con varias dependencias espera a que **todas** terminen antes de arrancar (fan-in). Ver `workflows/apb-wf-qa-evidence-v1.0.md` como primer caso de uso real.|

### 3.4.1 Dependencias de herramientas MCP: mínimo necesario

Al crear o revisar agentes, skills y workflows, identificar por tarea o fase las
capacidades externas realmente necesarias y declarar en el componente que las
usa los IDs de provider correspondientes en `depends_on`. Conservar las
dependencias corporativas obligatorias; no añadir providers de forma preventiva
solo porque estén disponibles. Revisar también las dependencias transitivas de
las skills y eliminar las que ya no se usan.

Documentar para cada capacidad su finalidad, si es imprescindible u opcional y
el acceso mínimo necesario (lectura o escritura). Una dependencia imprescindible
ausente debe bloquear la tarea o fase afectada; una opcional debe tener una
alternativa o limitación explícita. Los workflows documentan estas necesidades
por fase y agente, sin asumir que todos los pasos necesitan todos los MCP.
La declaración de metadatos no concede permisos: la configuración y las
políticas del runtime deciden qué servidores y herramientas se exponen.

Antes de aprobar cambios, contrastar las declaraciones con las herramientas
realmente ofrecidas y usadas, y verificar que no falten capacidades necesarias
ni se expongan herramientas ajenas a la tarea. Medir, cuando sea posible, el
impacto en calidad, éxito y consumo. Este criterio no implica que cada runtime
ya filtre automáticamente por herramienta individual o interprete todos los
campos: verificar y corregir esa integración por separado.

### 3.5 Provider
| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `provider_type` | enum | Sí | `knowledge`, `action`, `secret`. |
| `access_mode` | string | Sí | P.ej. `read-only`, `read-write`. |

### 3.6 Wrapper
| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `wraps` | string | Sí | Componente/repo de terceros envuelto. |
| `source_repo`, `source_license`, `source_commit` | string | Sí | Igual que en skill de terceros. |

### 3.7 Adapter
| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `runtime_target` | string | Sí | `copilot` o `claude`. |
| `adapted_components` | list[string] | No | IDs de skills/agentes ya adaptados. |

### 3.8 Anotaciones de campos del cuerpo (runtime Mother)

Las entradas de agente pueden declarar tipo/obligatoriedad, opciones y defaults documentados dentro del
paréntesis:
`- qa_mode (obligatorio, tipo: exclusive-choice[plan_only|Solo planificar|Prepara el plan sin ejecutar pruebas;plan_and_execute|Planificar y ejecutar|Ejecuta tras aprobar el plan]): modo de QA`.
Mother deriva el formulario de esta declaración; no se añade un segundo selector fijo. La clave
de input se obtiene aplicando el slug de la etiqueta (`qa_mode` → `qa_mode`).

`exclusive-choice` declara alternativas `valor|etiqueta|descripción` separadas por `;` y se renderiza
como grupo de opciones mutuamente excluyentes. `dynamic-multiselect` usa la misma metadata para
crear checkboxes accesibles; sus valores permitidos se serializan como array JSON dentro del input.
Mother puede añadir una opción de UI exclusiva, como `Todas`, que equivale al conjunto completo y
nunca se envía como valor. En QA, el modo inicial es `plan_and_execute` y `test_types` inicia con
todas las categorías declaradas. El preflight puede informar disponibilidad de cada opción, pero no
debe borrar opciones ni modificar silenciosamente el alcance elegido; la indisponibilidad se registra
como `blocked/not_run` en la evidencia. Ejemplo:

```text
- qa_mode (obligatorio, tipo: exclusive-choice[plan_only|Solo planificar|Prepara el plan sin ejecutar pruebas;plan_and_execute|Planificar y ejecutar|Ejecuta las suites tras la aprobación humana del plan]): modo de ejecución
- test_types (obligatorio, tipo: dynamic-multiselect[unit|Unitarias|Verifican unidades de código de forma aislada;integration|Integración|Verifican la interacción entre componentes; e2e|End-to-end|Validan flujos completos;security|Seguridad|Ejecutan comprobaciones disponibles;performance|Rendimiento|Miden tiempos y capacidad;accessibility|Accesibilidad|Comprueban criterios automatizables]): categorías de prueba
```

La descripción de cada valor forma parte del contrato visible. En cualquier campo se aplica la regla
de obligatoriedad declarada; defaults específicos de negocio deben documentarse en el agente y
resolverlos Mother de forma determinista. `Todas` debe equivaler explícitamente a todos los valores
del campo.

#### Campos con buscador (`lookup`)

<!-- [IA-GEN] Generado por APB AI Framework (Claude Code, a petición de Débora, 2026-12-15) — pendiente revisión humana -->

Cuando una entrada es un objeto que ya existe en Jira, GitHub o Sonar, declárala como `lookup[fuente]`
en lugar de texto libre. Mother muestra entonces un buscador contra el sistema de origen (por REST, sin
LLM) y guarda en el input el valor de origen:

| Fuente | Valor guardado | Ejemplo de declaración |
|---|---|---|
| `jira-issue` | clave de incidencia (`ARQ-123`) | `- Ticket origen (obligatorio, tipo: lookup[jira-issue]): incidencia a analizar` |
| `jira-epic` | clave de épica | `- Épica (opcional, tipo: lookup[jira-epic]): épica padre` |
| `jira-project` | clave de proyecto (`ARQ`) | `- Proyecto Jira (obligatorio, tipo: lookup[jira-project]): destino de los tickets` |
| `github-repo` | `owner/repo` | `- Repositorio (obligatorio, tipo: lookup[github-repo]): código a revisar` |
| `github-branch` | nombre de rama (depende del campo `github-repo` del mismo formulario) | `- Rama (opcional, tipo: lookup[github-branch]): rama base` |
| `sonar-project` | clave de proyecto Sonar | `- Proyecto Sonar (opcional, tipo: lookup[sonar-project]): análisis de calidad` |

Reglas:

- Una fuente desconocida o sin corchetes degrada el campo a texto libre, nunca rompe el formulario.
- El buscador solo devuelve lo incluido en la lista blanca de Mother (`Integrations:Lookups`), porque
  consulta con la credencial de servicio mientras no haya identidad de usuario.
- Si la fuente no responde (sin VPN, sin credencial), el campo admite escribir el valor a mano. El
  agente debe tratar el valor igual en ambos casos y validarlo con sus propias herramientas si lo necesita.

Los outputs pueden incluir una condición de entrega:
`- Informe (`qa-execution-report.md`) (tipo: fichero, destino: portal, condicion: qa_mode=plan_and_execute): resultados de la ejecución`.
Mother evalúa `condicion` contra los inputs de ejecución originales (no contra texto del modelo):
si falta la clave, la expresión está mal formada o el valor no coincide, el output no se crea.
Los componentes que declaren outputs condicionales deben describir en su Prompt de Sistema cuándo
se genera cada sección y mantener estable la etiqueta/nombre de fichero.

#### Entregables obligatorios y opcionales (desde 2026-12-15, auditoría H1/H10)

Cada bullet de `## 📤 Output Generado` es un entregable. Mother (PR #103) se los pasa al modelo
en el bloque «Entregables de este paso», con el encabezado exacto que usa para separarlos (el
nombre de fichero si lo hay; si no, la etiqueta). **El encabezado de la sección debe ser
literalmente «📤 Output Generado»**: «Salida Principal» o «Salida Esperada» no se reconocen, y
el check #29 de `validate_repo.py` lo detecta.

- Sin marca, el entregable es **obligatorio**: se genera siempre.
- `opcional`: el usuario decide al lanzar la ejecución si lo quiere. Si no lo marca, no se pide al
  modelo ni se extrae.
- `por-defecto: si|no` (solo junto a `opcional`): si sale marcado por defecto en el formulario.
  Sin esta marca, un opcional sale **desmarcado**.

Criterio recomendado: es obligatorio el entregable principal que consume el siguiente paso o que
requiere aprobación. Son opcionales los tickets Jira, los PR, los resúmenes para otras audiencias
y los anexos. Ejemplo:

```text
- Informe de riesgos (`risk-report.md`) (tipo: fichero)
- Resumen ejecutivo para dirección (tipo: texto, opcional)
- Ticket de seguimiento en Jira (tipo: ticket-jira, opcional, por-defecto: no)
```

### 3.9 Límites de composición del prompt en Mother (checks #32–#34)

Mother compone el prompt de cada paso con el «Prompt de Sistema» del agente, las skills declaradas (y sus
`depends_on`) y los ficheros `context/…md` citados en esos prompts. Tiene límites que el validador replica
(constantes `MOTHER_*` de `scripts/validate_repo.py`; si Mother los cambia, hay que actualizarlas):

- **Contexto:** como mucho **4** ficheros `context/` por agente, contando los citados por sus skills. Los
  demás se descartan sin avisar al modelo. Toda ruta citada debe existir (check #32).
- **Skills:** 90.000 caracteres en total y 16.000 por skill. Las que no caben pasan a «solo índice» (una
  línea de descripción). El validador avisa a partir del 80 % (check #33).
- **Stack:** las versiones las fija `APB_KNOWLEDGE_BASE.md` §3.1 y `STANDARD_DEVELOPMENT.md`; un componente no
  prescribe otras (`.NET 8/9`, `AutoMapper`) salvo como legado o migración (check #34).

---

## 4. Patrones de ID por tipo

| Tipo | Patrón | Ejemplo |
|---|---|---|
| Skill APB | `apb-{dominio}-{nombre}-v{major}.{minor}` | `apb-dev-code-review-v1.0` |
| Skill terceros | `third-{fuente}-{nombre}-v{major}.{minor}` | `third-anthropic-mcp-builder-v1.0` |
| Agent | `apb-agent-{nombre}-v{major}.{minor}` | `apb-agent-spec-engineer-v1.0` |
| Subagent | `apb-sub-{dominio}-{especialidad}-v{major}.{minor}` | `apb-sub-dev-django-v1.0` |
| Workflow | `apb-wf-{nombre}-v{major}.{minor}` | `apb-wf-sdd-full-v1.0` |
| Provider | `prov-{nombre}-v{major}.{minor}` | `prov-github-v1.0` |
| Wrapper | `wrap-{fuente}-{nombre}-v{major}.{minor}` | `wrap-hkuds-lightrag-v1.0` |
| Adapter | `adapter-{runtime}-v{major}.{minor}` | `adapter-claude-v1.0` |

**Regla de oro:** el `id` declarado en el frontmatter debe ser **idéntico** al nombre de archivo
(sin extensión `.md`). El validador rechaza cualquier discrepancia.

### 4.1 Versionado (check #35)

Decisión 2026-12-15 (revisión de componentes, F-10). El id y `version:` tienen papeles distintos:

- **El sufijo `-v{major}.{minor}` del id se fija al crear el componente y no cambia.** Es lo que citan
  workflows, `inputs:`, aprobaciones guardadas y ejecuciones fijadas en Mother; cambiarlo rompe todas
  esas referencias.
- **`version:` es SemVer `MAJOR.MINOR.PATCH`, sin sufijos** (`1.0.0-draft` no: el estado va en `status`).
  - PATCH: correcciones de texto o referencias. MINOR: capacidades nuevas compatibles. Ambos se suben
    **en el mismo fichero**.
  - MAJOR (cambio incompatible: inputs, outputs o contrato): **fichero nuevo** con id `-v{major+1}.0`, y el
    anterior pasa a `deprecated` con `deprecated_reason`. Por eso, en skills APB, agentes, subagentes y
    workflows, el MAJOR de `version:` debe coincidir con el del id.
- Las skills de terceros, providers, wrappers y adapters pueden reflejar la versión de origen, por lo que no se
  les exige la coincidencia de MAJOR, pero sí el formato sin sufijo.
- No se crean ficheros `-v{major}.{minor+1}` para cambios compatibles. (Los `-v1.1` de QA existentes son
  anteriores a esta regla.)

---

## 5. Referencias
- `GOVERNANCE.md` — estados y aprobadores.
- `CONTRIBUTING.md` — checklist de PR (debe citar este esquema).
- `scripts/validate_repo.py` — implementación del validador basado en este esquema.
