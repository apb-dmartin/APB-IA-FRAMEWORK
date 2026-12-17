# APB AI Framework — Temas pendientes (handover)

> Lista consolidada. El detalle vivo está en `discovery/PLAN_FASES_FUTURAS.md` (planificación), `discovery/HANDOFF_TECNICOS.md` (framework) y `discovery/ddd-sostrat-mj8/HANDOFF_SOSTRAT.md` (SÒSTRAT). En caso de discrepancia, prevalecen esos documentos. Prioridad: 🔴 alta · 🟡 media · 🟢 baja.

## A. Seguridad y compliance
| ID | Tema | Prio |
|---|---|---|
| S0 | Verificar que `.env` (tokens SonarQube) nunca se commiteó; rotar tokens al traspasar | 🔴 |
| S1 | Co-aprobar los 5 componentes candidatos (two-eyes, Ciberseguridad) | 🔴 |
| #94 | Decidir destino de publicación de la serie DDD SÒSTRAT (el repo es **público**; contiene información de negocio) antes de cualquier `git push` | 🔴 |
| S3 | Auditar que el plugin M365 no expone credenciales AKV | 🟡 |
| S4 | Reducir scopes OAuth de adapter-rovo (`write:confluence-content` demasiado amplio) | 🟡 |
| S5 | Ejecutar `apb-gov-org-risk-report` por agente/skill antes de desplegar | 🟡 |
| S6 | Validar DPIA/clasificación de datos con DPO (RGPD art. 30/35, ENS) | 🟡 |
| S7 | Gestión de supply chain de 59 componentes de terceros sin SHA verificado | 🟡 |
| S8 | Desactivar GitHub Actions del repo deprecado `apb-ai-skills` | 🟢 |

## B. Gobernanza
- Arrancar el ciclo de aprobación: **0 componentes APB propios aprobados**. Definir revisores y calendario.
- Activar la revisión semestral y verificar que `review-reminder.yml` funciona.

## C. Decisiones de arquitectura abiertas
| Ref | Decisión |
|---|---|
| #77/#80 | Motor de orquestación (Durable Functions, LangGraph o Temporal) |
| N8 / MCP-1..4 | Runtime de producción de agentes; despliegue del MCP Server APB; prioridad de skills a exponer; viabilidad Rovo→MCP; routing por LLM (solo si hay caso real) |
| #49 / DS3 | Mecanismo de distribución del Design System (npm privado / submódulo / CDN) |
| #78 | Tagging `runtime: rovo` |
| #23, #36, #87, #52 | Conversión .docx, agentes de licitación LCSP, proceso de migración cloud, email oficial de Arquitectura |

## D. Evolución técnica
- Retrofit de telemetría en componentes existentes (Fase #43).
- Optimización de tokens: **nada implementado** (corregido en el plan).
- Tests de comportamiento de agentes (hoy solo validación estructural).
- **Mother P-85 — Checkout GitHub de QA (parcialmente resuelto, 2026-12-07):** Mother reutiliza el token de lectura ya configurado para su MCP GitHub; no solicita token QA ni `source_code_path`, acepta varios `owner/repo` con refs opcionales y fija snapshots a SHA. Verificado HTTP 200 para el repo privado `apb-dmartin/APB.API.TRU`; form activo en localhost. La autorización de lectura la aplica GitHub, y el checkout conserva límites y extracción segura.
- **Mother P-87 — Dispatcher seguro de las seis suites QA (bloqueante):** aunque hay Playwright MCP, `playwright-smoke`, `axe-core-scan`, k6, Sonar MCP y `dotnet-test-runner`, no existe integración determinista, aislada y con evidencia por suite. El runner .NET actual ejecuta en el host y el TRX no distingue unit/integration. El preflight bloquea todas las categorías `plan_and_execute` antes del LLM para no ejecutar código remoto en el host ni reportar falsos resultados. Se incorporó `.mother-qa.json` v1 como manifiesto solo de datos y su parser valida schema, rutas, targets locales y límites declarados; no lanza runners ni constituye evidencia. El inventario TRU consultado muestra un test project en `APB.API.TRU`, ninguno detectado en `APB.APP.TRU`/`APB.HST.TRU`, ni config Playwright, scripts k6 o Docker Compose por convención; solo Mother escucha localmente en 3000/8080. Falta runner Docker con límites/aislamiento, descubrimiento/resolución de suite desde el manifiesto, dispatch/evidencia por suite, targets locales/scripts y, después del despliegue de la app, perfil de target Azure. No marcar P-87 resuelto ni relanzar QA completa hasta verificar esos runners.
  **Avance (2026-12-08):** las piezas que faltaban ya existen y están conectadas — runners Docker aislados por categoría (`infra/qa-runners/` en Mother), `QaSuiteDispatcher` (conecta manifiesto→runner→evidencia), `QaSuiteEvidenceBuilder` (artefacto real TRX/JSON, nunca PASS sin él) y, lo que cerraba el hueco real de invocación, la herramienta `qa_sandbox_runner` (`prov-qa-sandbox-runner-v1.0`, nuevo en este repo) ya declarada en `depends_on` de `apb-agent-qa-auto-v1.0` y de sus 4 subagentes (`apb-sub-qa-unit/e2e/security/performance-v1.0`), y bindeada en Mother (`AgentTools:Bindings`) — un agente real ya puede invocarla, no solo los tests unitarios de Mother. El preflight consulta el dispatcher por suite en vez de bloquear las seis incondicionalmente. **Pendiente real, no de código:** completar `.mother-qa.json` real de Truck Center (requiere PR contra esos repos, fuera de alcance de Mother/Framework) y la documentación/redespliegue local (Fase 1.6 del plan de Mother).
  **Avance (2026-12-08, Mother):** `.mother-qa.json` ya no depende solo de que el repo lo traiga — si falta una suite, Mother la infiere con evidencia real del checkout y la deja como entregable (nunca inventa `TargetUrl`/`SonarProjectKey`). Para e2e/accessibility/performance, Mother puede arrancar la app local (comando ya autorizado por el operador) y, si la suite requiere login sin credencial configurada, abre un navegador real para que el usuario lo haga y reutiliza esa sesión en el runner aislado — Mother nunca ve la contraseña. Nueva imagen `lighthouse` como evidencia complementaria de performance/accessibility.
  **Pendiente de decisión futura, anotado por el usuario (2026-12-08):** que el usuario entre la credencial a mano es un estado transitorio, no el destino — más adelante se usarán usuarios de prueba QA dedicados con credenciales guardadas en Azure, para que el mecanismo 1 (credencial ya configurada) sea el camino normal en Truck Center. Sin concretar todavía: el servicio Azure exacto, cómo se resuelve esa credencial desde Mother, y quién/cómo se aprovisionan y rotan esos usuarios.
- **Limpieza de worktrees locales (2026-12-08):** la divergencia del estándar MCP (commit `e82a89a`, antes solo en `main`) quedó resuelta al mergear `main` dentro de `integration/qa-evidence-local` en esta misma sesión; esa rama ya contiene el estándar. Sigue pendiente decidir/retirar el worktree `APB-IA-FRAMEWORK-mcp-standard-wt` (ligado a la rama `docs/minimo-mcp-estandar`, aún sin fusionar) y el resto de worktrees ya integrados. No hacer `git clean -fdx` ni borrar manualmente `.git/worktrees`. La retirada desde OneDrive puede seguir bloqueada por una denegación heredada `Todos: DeleteSubdirectoriesAndFiles`; reintentar y verificar el registro Git después de cada intento.
- ~~Bump del submódulo `domain-catalog` (#95)~~ **Hecho 2026-12-17:** apunta a `main` del catálogo (`64d20c7`, PR #2 del catálogo: 23 dominios y 27 bounded contexts de SÒSTRAT/EDI en `proposed`, fusionados por decisión de Débora sin revisión de Arquitectura). Antes apuntaba a `5e47e64`, que solo existía en una copia local.
- **Hecho 2026-12-17:** `apb-agent-ddd` 1.4.0 y `apb-sub-ddd-interview` 1.4.0 respetan el `status` del catálogo de dominios (solo `approved` es estable); lo exige el check #36 de `validate_repo.py` (SCHEMA §3.2). Pendiente: revisión de Arquitectura de los 27 bounded contexts en `proposed`.
- Normalizar codificación UTF-8 de workflows con caracteres corruptos.
- Alinear el esquema de componentes con el parser de Mother Portal (contrato compartido).

## E. Descomposición SÒSTRAT (resumen; detalle en HANDOFF_SOSTRAT)
- #96 Validación humana de los 24 dossiers (único bloqueo de sprint planning).
- #98 9 consumidores externos no contemplados (APB.API.CPR, IPB, CTS, AUT, REB, LRT, OPS, CRE…) — decidir convivencia antes de extraer.
- #93 5 decisiones DDD bloqueantes (PIF+SCPP, parent_domain, Clavegueram, evidencia de Aguada, mismatch Trámites de Cliente→Administración electrónica).
- #97 7 apps sin dominio en el catálogo (DGT, MPS, MPT, NTA, ADV, FLU, RCF).

## F. Documentación
- Enlazar `docs/handover/` desde `README.md`/`CONTINUIDAD_PROYECTO.md` o fusionarlo en los canónicos (regla "sin docs sueltos").
- Cifras (367 componentes, 8/8 bugs) proceden de handoff de jul-2026: revalidar con `generate_catalog.py`.

## G. Orden sugerido (primeros 60 días)
1. S0 + #94 (higiene de secretos y publicación).
2. Arrancar aprobaciones (S1, B).
3. Decidir motor de orquestación y distribución del DS.
4. #96 validación de dossiers → desbloquea sprint planning.
5. Telemetría y tests.
