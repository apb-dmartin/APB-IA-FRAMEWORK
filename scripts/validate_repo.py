#!/usr/bin/env python3
"""
validate_repo.py — Validador del APB AI Framework

Valida estructura, frontmatter YAML, IDs y referencias del repositorio
contra el esquema definido en context/apb/SCHEMA.md.

Uso:
    python scripts/validate_repo.py
    python scripts/validate_repo.py --path /ruta/al/repo
    python scripts/validate_repo.py --strict   # warnings cuentan como error

Salida:
    Código 0: sin errores (puede haber warnings)
    Código 1: errores encontrados
"""

import sys
import re
import argparse
from pathlib import Path
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

try:
    import yaml
except ImportError:
    print("❌ ERROR: PyYAML no está instalado. Ejecute: pip install pyyaml")
    sys.exit(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _frontmatter import (  # noqa: E402
    ComponentRecord,
    IGNORED_DIR_NAMES,
    iter_component_files,
    parse_frontmatter,
    scan_components,
)

# ──────────────────────────────────────────────────────────────────────────
# CONFIGURACIÓN — derivada de context/apb/SCHEMA.md
# ──────────────────────────────────────────────────────────────────────────

REQUIRED_ROOT_FILES = [
    "README.md", "SYSTEM.md", "GOVERNANCE.md", "CONTRIBUTING.md",
    "LICENSE.md", "INDEX.md", "DOMAIN_REGISTRY.md",
]

REQUIRED_FOLDERS = [
    "providers", "wrappers", "skills", "skills/apb-owned", "skills/third_party",
    "subagents", "agents", "workflows", "context/apb/standards",
    "context/apb/templates", "context/apb/policies", "discovery", "catalog",
    "scripts", "repo-scaffold/sdd-ready", "repo-scaffold/legacy-ready",
    "docs", "examples", "adapters/copilot", "adapters/claude", "tests",
]

# Carpetas que contienen componentes a validar individualmente, mapeadas a su "tipo"
COMPONENT_FOLDERS: Dict[str, str] = {
    "skills/apb-owned": "skill",
    "skills/third_party": "skill",
    "agents": "agent",
    "subagents": "subagent",
    "workflows": "workflow",
    "providers": "provider",
    "wrappers": "wrapper",
    "adapters": "adapter",
}

VALID_STATUSES = {
    "draft", "candidate", "under_review", "approved",
    "deprecated", "retired", "watchlist", "rejected",
}

VALID_AUTONOMY_LEVELS = {0, 1, 2, 3, 4}

# Dominios válidos — debe reflejar DOMAIN_REGISTRY.md
VALID_DOMAINS = {
    "development", "qa", "architecture", "discovery", "platform",
    "security", "governance", "operation", "documentation", "orchestration", "pm",
    "design",
}

ID_PATTERNS = {
    "skill_apb": re.compile(r"^apb-[a-z]+-[a-z0-9-]+-v\d+\.\d+$"),
    "skill_third_party": re.compile(r"^third-[a-z0-9]+-[a-z0-9-]+-v\d+\.\d+$"),
    "agent": re.compile(r"^apb-agent-[a-z0-9-]+-v\d+\.\d+$"),
    "subagent": re.compile(r"^apb-sub-[a-z0-9-]+-v\d+\.\d+$"),
    "workflow": re.compile(r"^apb-wf-[a-z0-9-]+-v\d+\.\d+$"),
    "provider": re.compile(r"^prov-[a-z0-9-]+-v\d+\.\d+$"),
    "wrapper": re.compile(r"^wrap-[a-z0-9-]+-v\d+\.\d+$"),
    "adapter": re.compile(r"^adapter-[a-z0-9-]+-v\d+\.\d+$"),
}

REQUIRED_COMMON_FIELDS = [
    "id", "name", "description", "version", "status",
    "owner", "domain", "created_date", "review_date",
]

REQUIRED_FIELDS_BY_TYPE = {
    "skill": ["autonomy_level"],
    "agent": ["autonomy_level", "skills", "runtime"],
    "subagent": ["parent_agent", "specialty"],
    "workflow": ["autonomy_level", "agents"],
    "provider": ["provider_type", "access_mode"],
    "wrapper": ["wraps", "source_repo", "source_license", "source_commit"],
    "adapter": ["runtime_target"],
}

SECRET_PATTERNS = [
    re.compile(r'password\s*=\s*[\'"][^\'"]+[\'"]', re.IGNORECASE),
    re.compile(r'api[_-]?key\s*[:=]\s*[\'"][^\'"]+[\'"]', re.IGNORECASE),
    re.compile(r'secret\s*[:=]\s*[\'"][^\'"]+[\'"]', re.IGNORECASE),
    re.compile(r'token\s*[:=]\s*[\'"][^\'"]+[\'"]', re.IGNORECASE),
    re.compile(r'connection[_-]?string\s*[:=]\s*[\'"][^\'"]+[\'"]', re.IGNORECASE),
]

IP_PATTERN = re.compile(
    r"\b(10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|"
    r"192\.168\.\d{1,3}\.\d{1,3})\b"
)

OLD_BRAND_PATTERNS = [
    re.compile(r"@apb\.es"),
    re.compile(r"Islas Baleares"),
    re.compile(r"Administraci[oó]n P[uú]blica de las Islas Baleares"),
]

# Nivel del check #18 (Estándar de Prompting). "WARNING" solo durante un
# retrofit en curso; el estado permanente es "ERROR" (anti-repetición:
# ningún componente puede existir sin el bloque canónico).
# Retrofit de 244 componentes completado 2026-07-02 → ERROR.
PROMPTING_STANDARD_LEVEL = "ERROR"

# Headings canónicos exigidos por PROMPTING_STANDARD.md §3 (literales, no
# traducir ni renombrar). El primero es la sección contenedora.
PROMPTING_SECTION = "## \U0001f9ed Estándar de Prompting"
PROMPTING_REQUIRED_HEADINGS = [
    "### Objetivo",
    "### Proceso (razonar → plan → aceptación → ejecutar)",
    "### Qué NO hacer",
    "### Ejemplo entrada → salida",
    "### Formato de respuesta",
    "### Separación SISTEMA / USUARIO",
]


# ──────────────────────────────────────────────────────────────────────────
# CLASES DE DATOS
# ──────────────────────────────────────────────────────────────────────────

@dataclass
class ValidationIssue:
    level: str  # ERROR, WARNING, INFO
    file: str
    message: str
    line: int = 0


@dataclass
class ValidationResult:
    errors: List[ValidationIssue] = field(default_factory=list)
    warnings: List[ValidationIssue] = field(default_factory=list)
    infos: List[ValidationIssue] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return len(self.errors) > 0

    @property
    def has_warnings(self) -> bool:
        return len(self.warnings) > 0

    def add(self, issue: ValidationIssue):
        {"ERROR": self.errors, "WARNING": self.warnings}.get(issue.level, self.infos).append(issue)


# ──────────────────────────────────────────────────────────────────────────
# UTILIDADES
# ──────────────────────────────────────────────────────────────────────────
# parse_frontmatter / iter_component_files / IGNORED_DIR_NAMES viven en
# scripts/_frontmatter.py (compartido con analyze_autonomy_landscape.py y
# generate_catalog.py) y quedan re-exportados aquí vía el import de arriba,
# así que 'vr.parse_frontmatter'/'vr.iter_component_files' (usado por
# tests/test_validate_repo.py) sigue funcionando sin cambios.


def id_pattern_for(component_type: str, rel_path: str) -> re.Pattern:
    if component_type == "skill":
        return ID_PATTERNS["skill_third_party"] if "third_party" in rel_path else ID_PATTERNS["skill_apb"]
    return ID_PATTERNS[component_type]


# ──────────────────────────────────────────────────────────────────────────
# VALIDACIONES
# ──────────────────────────────────────────────────────────────────────────

def validate_root_files(repo_path: Path, result: ValidationResult):
    for filename in REQUIRED_ROOT_FILES:
        if (repo_path / filename).exists():
            result.add(ValidationIssue("INFO", filename, "Archivo raíz presente"))
        else:
            result.add(ValidationIssue("ERROR", filename, "Archivo raíz obligatorio no encontrado"))


def validate_folder_structure(repo_path: Path, result: ValidationResult):
    for folder in REQUIRED_FOLDERS:
        if (repo_path / folder).exists():
            result.add(ValidationIssue("INFO", folder, "Carpeta presente"))
        else:
            result.add(ValidationIssue("WARNING", folder, f"Carpeta recomendada no encontrada: {folder}/"))


def validate_component_file(
    filepath: Path, repo_path: Path, component_type: str,
    result: ValidationResult, all_ids: Dict[str, str],
):
    rel_path = str(filepath.relative_to(repo_path))
    content = filepath.read_text(encoding="utf-8")
    metadata, found = parse_frontmatter(content)

    if not found:
        result.add(ValidationIssue(
            "ERROR", rel_path,
            "Frontmatter YAML obligatorio ausente o malformado. "
            "Ver context/apb/SCHEMA.md."
        ))
        return

    # 1. Campos comunes obligatorios
    for f in REQUIRED_COMMON_FIELDS:
        if f not in metadata or metadata[f] in (None, ""):
            result.add(ValidationIssue("ERROR", rel_path, f"Campo obligatorio ausente: '{f}'"))

    # 2. Campos específicos por tipo
    for f in REQUIRED_FIELDS_BY_TYPE.get(component_type, []):
        if f not in metadata or metadata[f] in (None, "", []):
            result.add(ValidationIssue(
                "ERROR", rel_path,
                f"Campo obligatorio del tipo '{component_type}' ausente: '{f}'"
            ))

    comp_id = str(metadata.get("id", "")).strip()

    # 3. Formato del ID
    if comp_id:
        pattern = id_pattern_for(component_type, rel_path)
        if not pattern.match(comp_id):
            result.add(ValidationIssue(
                "ERROR", rel_path,
                f"ID con formato no válido: '{comp_id}'. Ver context/apb/SCHEMA.md §4."
            ))

        # 4. ID == nombre de archivo (sin extensión)
        if comp_id != filepath.stem:
            result.add(ValidationIssue(
                "ERROR", rel_path,
                f"El 'id' del frontmatter ('{comp_id}') no coincide con el nombre de archivo "
                f"('{filepath.stem}')."
            ))

        # 5. ID duplicado en todo el repo
        if comp_id in all_ids:
            result.add(ValidationIssue(
                "ERROR", rel_path,
                f"ID duplicado: '{comp_id}' ya declarado en '{all_ids[comp_id]}'."
            ))
        else:
            all_ids[comp_id] = rel_path

    # 6. Estado válido
    status = metadata.get("status", "")
    if status and status not in VALID_STATUSES:
        result.add(ValidationIssue(
            "ERROR", rel_path,
            f"Estado no válido: '{status}'. Permitidos: {', '.join(sorted(VALID_STATUSES))}"
        ))

    # 7. Dominio válido
    domain = metadata.get("domain", "")
    if domain and domain not in VALID_DOMAINS:
        result.add(ValidationIssue(
            "ERROR", rel_path,
            f"Dominio no válido: '{domain}'. Permitidos: {', '.join(sorted(VALID_DOMAINS))}. "
            f"Ver DOMAIN_REGISTRY.md."
        ))

    # 8. Nivel de autonomía válido
    autonomy = metadata.get("autonomy_level")
    if autonomy is not None and autonomy not in VALID_AUTONOMY_LEVELS:
        result.add(ValidationIssue(
            "ERROR", rel_path, f"Nivel de autonomía no válido: {autonomy}. Permitidos: 0-4"
        ))

    # 9. Timeout policy (SYSTEM.md §5.1) — obligatorio para agent/subagent con autonomy_level >= 2
    if component_type in ("agent", "subagent") and isinstance(autonomy, int) and autonomy >= 2:
        max_duration = metadata.get("max_duration_minutes")
        if max_duration is None:
            result.add(ValidationIssue(
                "ERROR", rel_path,
                f"Nivel de autonomía {autonomy} >= 2 requiere declarar "
                f"'max_duration_minutes' (SYSTEM.md §5.1, timeout policy)."
            ))
        elif not isinstance(max_duration, int) or isinstance(max_duration, bool) or max_duration <= 0:
            result.add(ValidationIssue(
                "ERROR", rel_path,
                f"'max_duration_minutes' debe ser un entero positivo, se obtuvo: {max_duration!r}."
            ))

    # 9. Pin de versión real para wrappers/skills de terceros (nunca "HEAD";
    #    "unverified" es admisible solo junto con verified_date, GOVERNANCE.md §4.2)
    source_commit_val = str(metadata.get("source_commit", "")).strip()
    if source_commit_val.upper() == "HEAD" or source_commit_val.lower() == "main":
        result.add(ValidationIssue(
            "ERROR", rel_path,
            f"source_commit no puede ser '{source_commit_val}'; debe ser un commit/tag fijo "
            f"o 'unverified' + verified_date (GOVERNANCE.md §4.2)."
        ))
    elif source_commit_val.lower() == "unverified":
        if not metadata.get("verified_date"):
            result.add(ValidationIssue(
                "ERROR", rel_path,
                "source_commit='unverified' requiere declarar 'verified_date' (GOVERNANCE.md §4.2)."
            ))
        else:
            result.add(ValidationIssue(
                "WARNING", rel_path,
                f"source_commit pendiente de verificar (revisado manualmente el "
                f"{metadata.get('verified_date')}). Refinar a SHA real cuando haya acceso de red."
            ))

    # 10. Secretos hardcodeados
    for pattern in SECRET_PATTERNS:
        for m in pattern.finditer(content):
            text = m.group(0)
            text_lower = text.lower()
            is_reference_not_secret = (
                "keyvault" in text_lower or "secrets." in text_lower
                or "akv/" in text_lower  # referencia a Azure Key Vault
                or "vault_" in text_lower  # variable de Ansible Vault, no el secreto en sí
                or "{{" in text  # interpolación de variable (Jinja/Ansible), no literal
                or "replace_with" in text_lower or "<your" in text_lower  # placeholder explícito
            )
            if is_reference_not_secret:
                continue
            result.add(ValidationIssue(
                "ERROR", rel_path, f"Posible secreto hardcodeado: '{text[:50]}...'",
                line=content[:m.start()].count("\n") + 1,
            ))

    # 11. IPs internas
    for m in IP_PATTERN.finditer(content):
        result.add(ValidationIssue(
            "WARNING", rel_path, f"Posible IP interna detectada: {m.group(0)}",
            line=content[:m.start()].count("\n") + 1,
        ))

    # 12. Restos de marca antigua
    for pattern in OLD_BRAND_PATTERNS:
        if pattern.search(content):
            result.add(ValidationIssue(
                "ERROR", rel_path, f"Resto de marca/contacto antiguo detectado: '{pattern.pattern}'"
            ))

    # 13. Marcado IA obligatorio (POLICY_AI_USAGE §6)
    #     Todas las skills apb-owned deben incluir la sección de marcado de artefactos.
    #     Los agentes también, ya que orquestan y entregan artefactos.
    #     Ver: context/apb/standards/AI_MARKING_STANDARD.md
    _rp = rel_path.replace("\\", "/")
    _is_apb_skill = component_type == "skill" and "skills/apb-owned" in _rp
    _is_agent = component_type == "agent" and "agents/" in _rp
    if _is_apb_skill or _is_agent:
        if "## Marcado IA obligatorio" not in content:
            result.add(ValidationIssue(
                "ERROR", rel_path,
                "Falta la sección '## Marcado IA obligatorio (POLICY_AI_USAGE §6)'. "
                "Añadir según context/apb/standards/AI_MARKING_STANDARD.md."
            ))

    # 14. Comportamiento ante inputs incompletos (Sesión Calidad de Pruebas)
    #     Todas las skills apb-owned deben documentar qué hace el agente si un input es
    #     nulo, ambiguo o incompleto. Previene que el agente continúe sin datos suficientes.
    if _is_apb_skill:
        if "## ⚠️ Comportamiento ante inputs incompletos" not in content:
            result.add(ValidationIssue(
                "ERROR", rel_path,
                "Falta la sección '## ⚠️ Comportamiento ante inputs incompletos'. "
                "Añadir tabla con comportamiento para cada input obligatorio."
            ))

    # 15. Manejo de fallos en workflows (Sesión Calidad de Pruebas)
    #     Todos los workflows deben documentar qué ocurre si cada fase falla,
    #     si el fallo es bloqueante y quién decide la acción de recuperación.
    _is_workflow = component_type == "workflow" and "workflows/" in _rp
    if _is_workflow:
        if "## \U0001f6a8 Manejo de Fallos" not in content:
            result.add(ValidationIssue(
                "ERROR", rel_path,
                "Falta la sección '## 🚨 Manejo de Fallos'. "
                "Añadir tabla con fallo posible, si es bloqueante y acción para cada fase."
            ))

    # 16. System prompt en subagentes (gap detectado en Sesión Enriquecimiento C1)
    #     Todos los subagentes deben tener un prompt de sistema explícito con stack,
    #     principios de actuación y límites. Sin él el subagente no puede operar.
    _is_subagent = component_type == "subagent" and "subagents/" in _rp
    if _is_subagent:
        if "## \U0001f9e0 Prompt de Sistema" not in content:
            result.add(ValidationIssue(
                "ERROR", rel_path,
                "Falta la sección '## 🧠 Prompt de Sistema'. "
                "Añadir según context/apb/templates/SUBAGENT.md."
            ))

    # 17. Contratos de output inter-agente en workflows complejos (gap C1)
    #     Los workflows con ≥3 agentes deben definir qué entrega cada agente al siguiente.
    if _is_workflow:
        agents_list = metadata.get("agents") or []
        if len(agents_list) >= 3:
            if "## \U0001f4e1 Contratos de Output Inter-Agente" not in content:
                result.add(ValidationIssue(
                    "WARNING", rel_path,
                    f"Workflow con {len(agents_list)} agentes sin sección "
                    "'## 📡 Contratos de Output Inter-Agente'. "
                    "Añadir tabla de contratos entre agentes consecutivos."
                ))

    # 18. Estándar de Prompting (PROMPTING_STANDARD v1.0, punto #78)
    #     Skills apb-owned, agentes y subagentes deben incluir el bloque canónico
    #     completo (sección 🧭 + 6 headings). Ver context/apb/standards/PROMPTING_STANDARD.md §3.
    if _is_apb_skill or _is_agent or _is_subagent:
        if PROMPTING_SECTION not in content:
            result.add(ValidationIssue(
                PROMPTING_STANDARD_LEVEL, rel_path,
                "Falta la sección '## 🧭 Estándar de Prompting (PROMPTING_STANDARD v1.0)'. "
                "Añadir el bloque canónico según context/apb/standards/PROMPTING_STANDARD.md §3."
            ))
        else:
            missing_headings = [h for h in PROMPTING_REQUIRED_HEADINGS if h not in content]
            if missing_headings:
                result.add(ValidationIssue(
                    PROMPTING_STANDARD_LEVEL, rel_path,
                    "Bloque 'Estándar de Prompting' incompleto — faltan headings canónicos: "
                    + ", ".join(f"'{h}'" for h in missing_headings)
                    + ". No traducir ni renombrar (PROMPTING_STANDARD.md §3)."
                ))

    result.add(ValidationIssue("INFO", rel_path, f"Componente validado: {comp_id or '(sin id)'}"))


def validate_components(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
) -> Dict[str, str]:
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    all_ids: Dict[str, str] = {}
    for folder, component_type in COMPONENT_FOLDERS.items():
        folder_path = repo_path / folder
        if not folder_path.exists():
            result.add(ValidationIssue("WARNING", folder, "Carpeta no encontrada, se omite"))
            continue
        for record in scanned.values():
            if record.folder != folder:
                continue
            validate_component_file(record.path, repo_path, component_type, result, all_ids)
    return all_ids


def validate_references(
    repo_path: Path, result: ValidationResult, all_ids: Dict[str, str],
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """Verifica que toda referencia cruzada apunte a un ID que realmente
    existe en el repo. Cubre dos fuentes:
    1. Campos de frontmatter (skills, agents, subagents, depends_on, consumed_by).
    2. Menciones en el cuerpo markdown como `id-con-version` (tablas, listas,
       prosa) — donde históricamente han aparecido más roturas por IDs
       inventados o renombrados sin propagar el cambio.
    """
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    reference_fields = ["skills", "subagents", "agents", "depends_on", "consumed_by"]
    body_id_pattern = re.compile(r"`((?:apb|third|prov|wrap|adapter)-[a-z0-9-]+-v\d+\.\d+)`")

    for folder in COMPONENT_FOLDERS:
        folder_path = repo_path / folder
        if not folder_path.exists():
            continue
        for record in scanned.values():
            if record.folder != folder:
                continue
            rel_path = record.rel_path
            content = record.content
            metadata, found = record.metadata, record.found
            if not found:
                continue

            for field_name in reference_fields:
                refs = metadata.get(field_name)
                if not refs:
                    continue
                if isinstance(refs, str):
                    refs = [refs]
                for ref_id in refs:
                    if ref_id not in all_ids:
                        result.add(ValidationIssue(
                            "ERROR", rel_path,
                            f"Referencia rota en '{field_name}': '{ref_id}' no existe en el repo."
                        ))

            body_match = re.match(r"^---\s*\n.*?\n---\s*\n(.*)$", content, re.DOTALL)
            body = body_match.group(1) if body_match else content
            seen_in_body = set()
            for m in body_id_pattern.finditer(body):
                ref_id = m.group(1)
                if ref_id == metadata.get("id"):
                    continue  # auto-referencia (p.ej. el propio ID en un ejemplo)
                if ref_id not in all_ids and ref_id not in seen_in_body:
                    seen_in_body.add(ref_id)
                    # 18. Si la referencia incluye "(pendiente)" o "(planificado)" en el contexto
                    #     cercano, es un gap documentado intencionalmente — INFO, no WARNING.
                    #     El contexto cercano se busca en los 80 caracteres siguientes al match.
                    match_end = m.end()
                    nearby = body[match_end:match_end + 80]
                    is_documented_gap = "(pendiente)" in nearby or "(planificado)" in nearby
                    if is_documented_gap:
                        result.add(ValidationIssue(
                            "INFO", rel_path,
                            f"Gap documentado: '{ref_id}' marcado como pendiente de crear."
                        ))
                    else:
                        result.add(ValidationIssue(
                            "WARNING", rel_path,
                            f"Posible referencia rota en el cuerpo del documento: '{ref_id}' "
                            f"no existe en el repo. Verificar manualmente (puede ser un gap de "
                            f"catálogo real, no solo un error de escritura)."
                        ))


def validate_no_deprecated_wiring(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """Check #25 (Sesión 19, 2026-07-04, anti-repetición): ningún componente
    activo puede declarar en su wiring de frontmatter ('skills', 'subagents',
    'agents', 'depends_on') un componente con status 'deprecated' o 'retired'.
    Origen: al crear apb-agent-design-compliance-v1.0 se estuvo a punto de
    cablear apb-design-wcag-v1.0 (deprecada, consolidada en
    apb-qa-accessibility-v1.0) sin que nada lo detectara; el mismo defecto ya
    existía en apb-agent-accessibility-auditor-v1.0 (corregido esa sesión).
    Los componentes que están ellos mismos deprecated/retired quedan exentos
    (su wiring es histórico). 'consumed_by' no se comprueba: que una skill
    deprecada conserve la lista de sus antiguos consumidores es inocuo."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    wiring_fields = ["skills", "subagents", "agents", "depends_on"]

    # Mapa id → status de todos los componentes
    id_status: Dict[str, str] = {}
    for record in scanned.values():
        if record.found and record.metadata.get("id"):
            id_status[record.metadata["id"]] = str(record.metadata.get("status", "")).strip().lower()

    for folder in COMPONENT_FOLDERS:
        folder_path = repo_path / folder
        if not folder_path.exists():
            continue
        for record in scanned.values():
            if record.folder != folder:
                continue
            rel_path = record.rel_path
            meta, found = record.metadata, record.found
            if not found:
                continue
            own_status = str(meta.get("status", "")).strip().lower()
            if own_status in ("deprecated", "retired"):
                continue  # wiring histórico de un componente ya retirado
            for field_name in wiring_fields:
                refs = meta.get(field_name) or []
                if isinstance(refs, str):
                    refs = [refs]
                for ref_id in refs:
                    ref_status = id_status.get(ref_id)
                    if ref_status in ("deprecated", "retired"):
                        result.add(ValidationIssue(
                            "ERROR", rel_path,
                            f"Wiring a componente {ref_status} en '{field_name}': "
                            f"'{ref_id}'. Sustituir por su reemplazo (ver "
                            f"'deprecated_reason' de ese componente) — check #25."
                        ))


def validate_agent_subagent_consistency(
    repo_path: Path, result: ValidationResult, all_ids: Dict[str, str],
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """Verifica que la relación agente↔subagente sea coherente en ambos
    sentidos: si un agente declara un subagent en su lista 'subagents', ese
    subagent debe declarar el ID (no el nombre) de ese mismo agente en su
    campo 'parent_agent'.

    Un subagente puede ser referenciado (reutilizado) por varios agentes en su
    array 'subagents' sin cambiar su propio 'parent_agent' — el subagente solo
    tiene un dueño formal, pero puede ser invocado por otros agentes. Por eso
    se acumulan todos los agentes que referencian cada subagente en un set, en
    vez de sobreescribir con el último visto en orden alfabético de fichero."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    agent_to_subagents: Dict[str, Set[str]] = {}
    agents_folder = repo_path / "agents"
    if not agents_folder.exists():
        return
    for record in scanned.values():
        if record.folder != "agents":
            continue
        metadata, found = record.metadata, record.found
        if not found:
            continue
        agent_id = metadata.get("id")
        for sub_id in (metadata.get("subagents") or []):
            agent_to_subagents.setdefault(sub_id, set()).add(agent_id)

    subagents_folder = repo_path / "subagents"
    if not subagents_folder.exists():
        return
    for record in scanned.values():
        if record.folder != "subagents":
            continue
        rel_path = record.rel_path
        metadata, found = record.metadata, record.found
        if not found:
            continue
        sub_id = metadata.get("id")
        declared_parent = str(metadata.get("parent_agent", "")).strip()

        if declared_parent and declared_parent not in all_ids:
            result.add(ValidationIssue(
                "ERROR", rel_path,
                f"'parent_agent' debe ser el ID del agente (p.ej. 'apb-agent-x-v1.0'), "
                f"no un nombre legible: '{declared_parent}'."
            ))
            continue

        expected_parents = agent_to_subagents.get(sub_id)
        if expected_parents and declared_parent not in expected_parents:
            result.add(ValidationIssue(
                "ERROR", rel_path,
                f"Inconsistencia agente↔subagente: {sorted(expected_parents)} "
                f"listan este subagent, pero 'parent_agent' aquí es "
                f"'{declared_parent}' (no coincide con ninguno)."
            ))


def validate_bidirectional_wiring(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """Verifica el cableado bidireccional entre agentes/subagentes y entre
    agentes/skills APB:
    - Si un subagente declara 'parent_agent: X', el agente X debe listarlo en
      'subagents:'. Si no → WARNING.
    - Si una skill APB declara 'consumed_by: [Y]', el agente Y debe listarla en
      'skills:'. Si no → WARNING.
    Complementa a validate_agent_subagent_consistency (que verifica el sentido
    contrario: agente lista subagente pero subagente no declara padre)."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)

    # Construir mapa agente → set de subagentes declarados
    agent_subagents: Dict[str, set] = {}
    agents_folder = repo_path / "agents"
    if agents_folder.exists():
        for record in scanned.values():
            if record.folder != "agents":
                continue
            meta, found = record.metadata, record.found
            if not found:
                continue
            aid = meta.get("id")
            if aid:
                agent_subagents[aid] = set(meta.get("subagents") or [])

    # Construir mapa agente → set de skills declaradas
    agent_skills: Dict[str, set] = {}
    if agents_folder.exists():
        for record in scanned.values():
            if record.folder != "agents":
                continue
            meta, found = record.metadata, record.found
            if not found:
                continue
            aid = meta.get("id")
            if aid:
                agent_skills[aid] = set(meta.get("skills") or [])

    # Check 1: subagente declara parent_agent pero padre no lo lista
    subagents_folder = repo_path / "subagents"
    if subagents_folder.exists():
        for record in scanned.values():
            if record.folder != "subagents":
                continue
            rel = record.rel_path
            meta, found = record.metadata, record.found
            if not found:
                continue
            sub_id = meta.get("id")
            parent = str(meta.get("parent_agent", "")).strip()
            if parent and parent in agent_subagents:
                if sub_id not in agent_subagents[parent]:
                    result.add(ValidationIssue(
                        "WARNING", rel,
                        f"Wiring unidireccional: este subagente declara "
                        f"'parent_agent: {parent}' pero ese agente no lo lista "
                        f"en 'subagents:'. Añadir '{sub_id}' al frontmatter de "
                        f"agents/{parent}.md."
                    ))

    # Check 2: skill APB declara consumed_by pero agente no la lista
    for folder in ["skills/apb-owned"]:
        folder_path = repo_path / folder
        if not folder_path.exists():
            continue
        for record in scanned.values():
            if record.folder != folder:
                continue
            rel = record.rel_path
            meta, found = record.metadata, record.found
            if not found:
                continue
            skill_id = meta.get("id")
            consumed_by = meta.get("consumed_by") or []
            if isinstance(consumed_by, str):
                consumed_by = [consumed_by]
            for agent_id in consumed_by:
                if agent_id in agent_skills and skill_id not in agent_skills[agent_id]:
                    result.add(ValidationIssue(
                        "WARNING", rel,
                        f"Wiring unidireccional: skill declara 'consumed_by: "
                        f"{agent_id}' pero ese agente no la lista en 'skills:'. "
                        f"Añadir '{skill_id}' al frontmatter de "
                        f"agents/{agent_id}.md."
                    ))


CYCLE_EDGE_FIELDS = ["skills", "subagents", "agents", "depends_on"]


def validate_no_circular_dependencies(
    repo_path: Path, result: ValidationResult, all_ids: Dict[str, str] = None,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """Detecta dependencias circulares — de cualquier longitud, no solo
    directas de 2 nodos — en el grafo de wiring de TODO el repo (no solo
    skills): aristas desde 'skills', 'subagents', 'agents' y 'depends_on' de
    cualquier componente. 'consumed_by' se excluye deliberadamente: es la
    relación inversa de 'skills'/'depends_on' del consumidor, incluirla
    duplicaría/invertiría aristas ya cubiertas.

    Recorre el grafo con DFS de 3 colores (blanco/gris/negro) para detectar
    back-edges (ciclos de cualquier longitud, no solo A↔B). Relaciones
    bidireccionales genuinas (skills/agentes complementarios) deben
    documentarse en el cuerpo como 'relacionados', no como referencia cruzada
    en estos campos."""
    graph: Dict[str, List[str]] = {}
    edge_field: Dict[Tuple[str, str], str] = {}

    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)

    if all_ids is None:
        all_ids = {}
        for record in scanned.values():
            if record.found and record.metadata.get("id"):
                all_ids[record.metadata["id"]] = record.rel_path

    for folder in COMPONENT_FOLDERS:
        folder_path = repo_path / folder
        if not folder_path.exists():
            continue
        for record in scanned.values():
            if record.folder != folder:
                continue
            metadata, found = record.metadata, record.found
            if not found:
                continue
            comp_id = metadata.get("id")
            if not comp_id:
                continue
            graph.setdefault(comp_id, [])
            for field_name in CYCLE_EDGE_FIELDS:
                refs = metadata.get(field_name) or []
                if isinstance(refs, str):
                    refs = [refs]
                for ref_id in refs:
                    if ref_id in all_ids:
                        graph[comp_id].append(ref_id)
                        edge_field[(comp_id, ref_id)] = field_name

    WHITE, GRAY, BLACK = 0, 1, 2
    color: Dict[str, int] = {node: WHITE for node in graph}
    reported_cycles = set()

    def report_cycle(cycle: List[str]):
        chain = " → ".join(cycle)
        edges_detail = "; ".join(
            f"{cycle[i]} --[{edge_field.get((cycle[i], cycle[i + 1]), '?')}]--> {cycle[i + 1]}"
            for i in range(len(cycle) - 1)
        )
        result.add(ValidationIssue(
            "ERROR", cycle[0],
            f"Dependencia circular detectada: {chain}. Cadena de wiring: "
            f"{edges_detail}. Romper el ciclo eliminando o invirtiendo una de "
            f"estas referencias (revisar cuál componente debería depender del "
            f"otro, no al revés)."
        ))

    def dfs(node: str, path: List[str]):
        color[node] = GRAY
        path.append(node)
        for neighbor in graph.get(node, []):
            if color.get(neighbor, WHITE) == WHITE:
                dfs(neighbor, path)
            elif color.get(neighbor) == GRAY:
                cycle_start = path.index(neighbor)
                cycle = path[cycle_start:] + [neighbor]
                key = frozenset(cycle)
                if key not in reported_cycles:
                    reported_cycles.add(key)
                    report_cycle(cycle)
        path.pop()
        color[node] = BLACK

    for node in list(graph.keys()):
        if color[node] == WHITE:
            dfs(node, [])


def validate_version_drift(
    repo_path: Path, result: ValidationResult, all_ids: Dict[str, str],
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """Check E-T3: si un agente referencia una skill cuya major version es
    inferior a la última disponible en el repo, emite WARNING para que el
    equipo actualice la referencia o ancle explícitamente la versión antigua.

    Ejemplo: agente usa 'apb-foo-v1.0' pero el repo tiene 'apb-foo-v2.0'
    → WARNING. Ignorado si la skill referenciada no existe en all_ids (ya lo
    detecta validate_references como ERROR de referencia rota)."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)

    _v_pattern = re.compile(r"^(.+)-v(\d+)\.\d+$")

    # Mapa base_name → major version más alta disponible en el repo
    base_to_max_major: Dict[str, int] = {}
    for comp_id in all_ids:
        m = _v_pattern.match(comp_id)
        if m:
            base, major_str = m.group(1), m.group(2)
            major = int(major_str)
            if major > base_to_max_major.get(base, 0):
                base_to_max_major[base] = major

    agents_folder = repo_path / "agents"
    if not agents_folder.exists():
        return

    for record in scanned.values():
        if record.folder != "agents":
            continue
        rel = record.rel_path
        meta, found = record.metadata, record.found
        if not found:
            continue
        for skill_ref in (meta.get("skills") or []):
            m = _v_pattern.match(skill_ref)
            if not m:
                continue
            base, ref_major = m.group(1), int(m.group(2))
            max_major = base_to_max_major.get(base, ref_major)
            if ref_major < max_major:
                result.add(ValidationIssue(
                    "WARNING", rel,
                    f"Version drift en skill '{skill_ref}': el repo tiene "
                    f"'{base}-v{max_major}.x'. Actualizar la referencia o "
                    f"documentar explícitamente por qué se ancla en v{ref_major}."
                ))


def validate_harness_cold_start(repo_path: Path, result: ValidationResult):
    """19. Cold-Start Test + infraestructura del harness (SYSTEM.md §10, punto #83).

    El repo es el System of Record: debe responder por sí solo las 5 preguntas
    cold-start y contener el scaffolding del harness. Mensajes 'bolígrafo rojo':
    indican qué falta y dónde reponerlo (GOVERNANCE.md §8.2)."""
    # Las 5 preguntas cold-start → archivo que las responde
    cold_start_map = {
        "¿Qué es el sistema?": "README.md",
        "¿Cómo está organizado?": "INDEX.md",
        "¿Cómo se ejecuta?": "SYSTEM.md",
        "¿Cómo se verifica?": "scripts/validate_repo.py",
        "¿Dónde estamos ahora?": "discovery/CONTINUIDAD_PROYECTO.md",
    }
    for question, rel in cold_start_map.items():
        path = repo_path / rel
        if not path.exists() or path.stat().st_size == 0:
            result.add(ValidationIssue(
                "ERROR", rel,
                f"Cold-Start Test roto: falta o está vacío el archivo que responde "
                f"'{question}'. Reponer {rel} (SYSTEM.md §10.2)."
            ))

    # Secciones de gobernanza del harness
    system_md = repo_path / "SYSTEM.md"
    if system_md.exists() and "## 10. Harness Engineering" not in system_md.read_text(encoding="utf-8"):
        result.add(ValidationIssue(
            "ERROR", "SYSTEM.md",
            "Falta la sección '## 10. Harness Engineering'. Restaurarla (punto #83, sesión 2026-07-02)."
        ))
    gov_md = repo_path / "GOVERNANCE.md"
    if gov_md.exists() and "## 8. Disciplina operacional del harness" not in gov_md.read_text(encoding="utf-8"):
        result.add(ValidationIssue(
            "ERROR", "GOVERNANCE.md",
            "Falta la sección '## 8. Disciplina operacional del harness'. Restaurarla (punto #83)."
        ))

    # Scaffolding harness-ready completo
    for rel in ("repo-scaffold/harness-ready/AGENTS.md",
                "repo-scaffold/harness-ready/PROGRESS.md",
                "repo-scaffold/harness-ready/FEATURES.md",
                "repo-scaffold/harness-ready/init_check.py"):
        if not (repo_path / rel).exists():
            result.add(ValidationIssue(
                "ERROR", rel,
                f"Scaffold del harness incompleto: falta {rel}. "
                "Restaurarlo desde el historial git (SYSTEM.md §10)."
            ))

    result.add(ValidationIssue("INFO", "SYSTEM.md", "Harness / Cold-Start verificado"))


def validate_test_plan_methodology(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """20. Metodología de planes de pruebas (punto #82, sesión QA-2 2026-07-02).

    Toda skill apb-owned de plan de pruebas (id contiene 'test-plan') debe
    referenciar el estándar corporativo TEST_PLAN_STANDARD, para que la
    metodología (orden de fuentes, procedencia múltiple, secciones obligatorias,
    gobernanza, no-regresión) no derive en silencio. Mensaje 'bolígrafo rojo'."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    standard_rel = "context/apb/standards/TEST_PLAN_STANDARD.md"
    standard_path = repo_path / standard_rel

    qa_folder = repo_path / "skills" / "apb-owned" / "qa"
    if not qa_folder.exists():
        return
    referencing = []
    for record in scanned.values():
        if not record.rel_path.replace("\\", "/").startswith("skills/apb-owned/qa/"):
            continue
        meta, found = record.metadata, record.found
        if not found:
            continue
        cid = str(meta.get("id", ""))
        if "test-plan" not in cid:
            continue
        referencing.append(cid)
        body = record.content
        if "TEST_PLAN_STANDARD" not in body:
            result.add(ValidationIssue(
                "ERROR", record.rel_path,
                "Skill de plan de pruebas sin referencia a 'TEST_PLAN_STANDARD'. "
                f"Añadir el enlace al estándar ({standard_rel}) en el cuerpo (punto #82)."
            ))

    # Si hay skills que lo referencian, el estándar debe existir
    if referencing and not standard_path.exists():
        result.add(ValidationIssue(
            "ERROR", standard_rel,
            "Falta el estándar TEST_PLAN_STANDARD.md referenciado por las skills de "
            "plan de pruebas. Restaurarlo (punto #82, sesión QA-2)."
        ))
    result.add(ValidationIssue("INFO", standard_rel, "Metodología de planes de pruebas verificada"))


def validate_unified_plan_conservation(repo_path: Path, result: ValidationResult):
    """21. Conservación íntegra al unificar planes de pruebas (TEST_PLAN_STANDARD §3.1).

    Anti-repetición del error 2026-07-02: unificar debe conservar TODO el contenido
    de las fuentes (pruebas Y narrativa), no resumir. Se verifica sobre el ejemplo
    canónico QA_TRU_TruckCenter_UNIFICADO.md que:
      (a) referencia cada fuente archivada en docs/qa/examples/sources/, y
      (b) contiene los encabezados narrativos obligatorios que las fuentes aportan.
    La pérdida silenciosa de un bloque es un defecto bloqueante → ERROR 'bolígrafo rojo'."""
    examples_dir = repo_path / "docs" / "qa" / "examples"
    unified = examples_dir / "QA_TRU_TruckCenter_UNIFICADO.md"
    sources_dir = examples_dir / "sources"
    if not unified.exists():
        return  # sin ejemplo canónico no hay nada que verificar
    unified_rel = str(unified.relative_to(repo_path))
    body = unified.read_text(encoding="utf-8")

    # (a) cada fuente archivada debe estar referenciada por su nombre en el unificado
    if sources_dir.exists():
        for src in sorted(sources_dir.glob("*.md")):
            if src.name not in body:
                result.add(ValidationIssue(
                    "ERROR", unified_rel,
                    f"El plan unificado no referencia la fuente archivada '{src.name}'. "
                    "Unificar debe conservar la trazabilidad de todas las fuentes "
                    "(TEST_PLAN_STANDARD §3.1 — conservación íntegra)."
                ))

    # (b) encabezados narrativos obligatorios (pérdida silenciosa = defecto bloqueante)
    required_sections = [
        "Incidencias históricas",
        "Proyectos futuros",
        "Modelo de datos",
        "Funcionalidad detallada",
        "Documentos de referencia",
    ]
    lowered = body.lower()
    for section in required_sections:
        if section.lower() not in lowered:
            result.add(ValidationIssue(
                "ERROR", unified_rel,
                f"El plan unificado ha perdido la sección '{section}'. Unificar NUNCA "
                "elimina información (TEST_PLAN_STANDARD §3.1). Reincorpórela desde las fuentes."
            ))

    # (c) esquema de ID canónico {APP}-B{NN}-T{NN} (TEST_PLAN_STANDARD §3.2, anti-repetición 2026-07-03)
    canonical_ids = re.findall(r"\bTRU-B\d{2}-T\d{2}\b", body)
    if not canonical_ids:
        result.add(ValidationIssue(
            "ERROR", unified_rel,
            "El plan unificado no usa el esquema de ID canónico 'TRU-B{NN}-T{NN}' "
            "(TEST_PLAN_STANDARD §3.2). No derivar de vuelta a numeración plana sin bloque."
        ))

    result.add(ValidationIssue("INFO", unified_rel, "Conservación íntegra del plan unificado verificada"))


def validate_agnostic_root_routing(repo_path: Path, result: ValidationResult):
    """22. Routing raíz agnóstico de LLM y herramienta (SYSTEM.md §4.3, §10.1).

    Anti-deriva (sesión 2026-07-03, feedback de Debora: 'nuestro framework debe
    ser agnóstico al LLM y la herramienta'): AGENTS.md es la fuente única de
    reglas permanentes. Las vistas por runtime (CLAUDE.md, .github/copilot-
    instructions.md) deben existir y ser ficheros DELGADOS que remitan a
    AGENTS.md, nunca reglas duplicadas de forma independiente. Si AGENTS.md
    falta, o una vista no lo referencia, el punto de entrada de esa herramienta
    puede divergir en silencio de la fuente única — ERROR 'bolígrafo rojo'."""
    agents_path = repo_path / "AGENTS.md"
    if not agents_path.exists() or agents_path.stat().st_size == 0:
        result.add(ValidationIssue(
            "ERROR", "AGENTS.md",
            "Falta el routing file raíz agnóstico AGENTS.md (SYSTEM.md §10.1, §4.3). "
            "Sin él, cada herramienta (Claude Code, GitHub Copilot...) puede acabar "
            "con sus propias reglas divergentes."
        ))
        return  # sin AGENTS.md no hay fuente contra la que comparar las vistas

    runtime_views = {
        "CLAUDE.md": repo_path / "CLAUDE.md",
        ".github/copilot-instructions.md": repo_path / ".github" / "copilot-instructions.md",
    }
    for rel, path in runtime_views.items():
        if not path.exists() or path.stat().st_size == 0:
            result.add(ValidationIssue(
                "ERROR", rel,
                f"Falta el punto de entrada '{rel}' para su herramienta, o está vacío. "
                "Debe existir como fichero delgado que remita a AGENTS.md (SYSTEM.md §10.1)."
            ))
            continue
        if "AGENTS.md" not in path.read_text(encoding="utf-8"):
            result.add(ValidationIssue(
                "ERROR", rel,
                f"'{rel}' no referencia AGENTS.md. Las vistas por runtime deben derivar "
                "de la fuente única de reglas, nunca duplicarlas de forma independiente "
                "(SYSTEM.md §10.1, riesgo de deriva silenciosa entre herramientas)."
            ))

    result.add(ValidationIssue("INFO", "AGENTS.md", "Routing raíz agnóstico de LLM/herramienta verificado"))


def validate_execution_and_approval_methodology(repo_path: Path, result: ValidationResult):
    """23. Roles + usuario de ejecución + destino + aprobación del informe
    (TEST_PLAN_STANDARD v1.3.0, Fase I, 2026-07-03).

    Anti-deriva: las secciones obligatorias de la Fase I no deben perderse en
    silencio ni de la plantilla, ni del estándar, ni del ejemplo canónico:
      - Estándar: «Roles de usuario y usuario de ejecución», «Aprobación del
        informe», «Destino de ejecución».
      - Plantilla: columna «Rol requerido», «Acta de aprobación», «Usuario de
        ejecución».
      - Ejemplo canónico: columna «Rol requerido» en la matriz de casos.
    Si falta alguno → ERROR 'bolígrafo rojo'."""
    standard = repo_path / "context" / "apb" / "standards" / "TEST_PLAN_STANDARD.md"
    template = repo_path / "context" / "apb" / "templates" / "TEST_PLAN.md"
    unified = repo_path / "docs" / "qa" / "examples" / "QA_TRU_TruckCenter_UNIFICADO.md"

    checks = [
        (standard, [
            "Roles de usuario y usuario de ejecución",
            "Aprobación del informe",
            "Destino de ejecución",
        ]),
        (template, [
            "Rol requerido",
            "Acta de aprobación",
            "Usuario de ejecución",
        ]),
        (unified, [
            "Rol requerido",
        ]),
    ]
    for path, needles in checks:
        if not path.exists():
            continue  # su ausencia la cubren otros checks (#82/#21)
        rel = str(path.relative_to(repo_path))
        body = path.read_text(encoding="utf-8")
        for needle in needles:
            if needle not in body:
                result.add(ValidationIssue(
                    "ERROR", rel,
                    f"Falta el elemento obligatorio de Fase I '{needle}' "
                    f"(TEST_PLAN_STANDARD v1.3.0 §6.2/§9.1/§9.2). No debe derivar en silencio."
                ))
    result.add(ValidationIssue("INFO", "context/apb/standards/TEST_PLAN_STANDARD.md",
                               "Metodología de roles/ejecución/aprobación (Fase I) verificada"))


def validate_execution_report_evidence_methodology(repo_path: Path, result: ValidationResult):
    """24. Informe de ejecución: entrega dual + casos no ejecutados + evidencia vídeo
    (TEST_PLAN_STANDARD v1.4.0 §5.15/§7.1/§7.2, 2026-07-03).

    Anti-repetición del error 2026-07-03: se generó un informe de ejecución de QA
    (TruckCenter) solo en '.md' (sin '.html' corporativo), sin listar por ID los
    casos NO ejecutados (solo un recuento agregado), y con un GIF presentado como
    evidencia de sesión completa sin verificar su cobertura real (tope de
    fotogramas de la herramienta de captura). El informe en sí vive en el repo de
    cada aplicación (fuera de este repo, TEST_PLAN_STANDARD §7), así que este
    check no puede inspeccionar informes concretos de apps — verifica que las
    fuentes normativas del framework (estándar + skill de navegación exploratoria)
    no pierdan en silencio estas tres obligaciones, que es lo que falló esta vez."""
    standard = repo_path / "context" / "apb" / "standards" / "TEST_PLAN_STANDARD.md"
    exploratory_skill = repo_path / "skills" / "apb-owned" / "qa" / "apb-qa-exploratory-nav-v1.0.md"

    checks = [
        (standard, [
            "Casos NO ejecutados",
            "vídeo real",
            "Nunca solo",
        ]),
        (exploratory_skill, [
            "Casos NO ejecutados",
            "HTML",
        ]),
    ]
    for path, needles in checks:
        if not path.exists():
            continue  # su ausencia la cubren otros checks (#82/#20)
        rel = str(path.relative_to(repo_path))
        body = path.read_text(encoding="utf-8")
        for needle in needles:
            if needle not in body:
                result.add(ValidationIssue(
                    "ERROR", rel,
                    f"Falta el elemento obligatorio de evidencia de ejecución '{needle}' "
                    f"(TEST_PLAN_STANDARD v1.4.0 §5.15/§7.1/§7.2). No debe derivar en silencio "
                    "— un informe sin esto vuelve a ser incompleto como el del 2026-07-03."
                ))
    result.add(ValidationIssue("INFO", "context/apb/standards/TEST_PLAN_STANDARD.md",
                               "Metodología de evidencia de informes de ejecución (entrega dual, "
                               "casos no ejecutados, vídeo) verificada"))


# IDs de componente citados como entregables en el plan (mismo prefijo que el
# resto de referencias del repo). Requiere versión (-vX.Y) para no confundir con
# menciones de familias/repos externos sin versión (p.ej. 'apb-ai-skills').
PLAN_DELIVERABLE_ID_RE = re.compile(
    r"`((?:apb|third|prov|wrap|adapter)-[a-z0-9-]+-v\d+\.\d+)`"
)
# Marcadores que, cerca del ID, indican que el plan lo declara explícitamente
# NO entregado (gap documentado o decisión de no crearlo) — no es un desfase.
PLAN_NEGATION_MARKERS = (
    "(pendiente)", "(planificado)", "diferido", "no se creó", "no se cre",
    "sin crear", "no existe", "hipotétic",
)


def validate_plan_deliverables_exist(repo_path: Path, result: ValidationResult, all_ids: Dict[str, str]):
    """26. Reconciliación plan↔repo (2026-07-04, anti-repetición).

    Origen: auditoría de desfase 2026-07-04 (discovery/AUDITORIA_DESFASE_PLAN_REPO.md)
    + riesgo R11 ya declarado en el propio plan ('Plan ↔ repo desincronizado') +
    precedente real #56–#76 (el plan afirmaba entregables que hubo que reconciliar
    a mano). El desfase que este check evita es 'DRIFT-repo': una sesión marcada
    CERRADA que declara un componente que NO existe en el repo.

    Alcance conservador para no generar falsos positivos: solo filas de tabla
    (empiezan por '|') de discovery/PLAN_FASES_FUTURAS.md que contienen 'CERRADA',
    y solo los IDs de componente con versión citados en ellas (entre backticks).
    Se excluyen los IDs con un marcador de negación cercano (gap documentado o
    decisión de no crear). Si un ID así declarado no existe en el repo → ERROR
    'bolígrafo rojo': corrige el plan o crea el componente."""
    plan_path = repo_path / "discovery" / "PLAN_FASES_FUTURAS.md"
    if not plan_path.exists():
        return
    rel = str(plan_path.relative_to(repo_path))
    seen: Set[str] = set()
    for lineno, line in enumerate(plan_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.lstrip().startswith("|") or "CERRADA" not in line:
            continue
        for m in PLAN_DELIVERABLE_ID_RE.finditer(line):
            comp_id = m.group(1)
            nearby = line[max(0, m.start() - 40): m.end() + 40].lower()
            if any(neg in nearby for neg in PLAN_NEGATION_MARKERS):
                continue
            if comp_id in all_ids or comp_id in seen:
                continue
            seen.add(comp_id)
            result.add(ValidationIssue(
                "ERROR", rel,
                f"Desfase plan↔repo (check #26): una sesión marcada CERRADA declara el "
                f"entregable '{comp_id}' pero ese componente no existe en el repo. "
                f"Corrige la afirmación del plan o crea el componente (ver "
                f"discovery/AUDITORIA_DESFASE_PLAN_REPO.md).",
                line=lineno,
            ))
    result.add(ValidationIssue("INFO", rel, "Reconciliación plan↔repo (entregables CERRADA) verificada"))


def validate_procedure_load_instructions(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """27. Procedimientos nombrados sin instrucción de carga (hallazgo Débora,
    2026-07-06, sobre discovery/examples/INFORME_RIESGOS_ARQ-3684_APB.API.FIL.md).

    La skill apb-gov-org-risk-report-v1.0 nombraba PROCEDURE_NONCOMPLIANCE_MANAGEMENT_v1.0
    en prosa (sin ruta literal al fichero) mientras que PROCEDURE_RISK_EVALUATION sí tenía
    ruta y un paso "Aplica" explícito en el mismo prompt — y el informe generado aplicó a
    fondo el segundo procedimiento e ignoró casi por completo el primero. Nombrar un
    PROCEDURE_* por su nombre sin la ruta literal al fichero en el mismo componente es
    indistinguible, para el modelo, de una referencia decorativa. Este check exige que
    cualquier skill/agente/workflow que mencione un PROCEDURE_* por nombre incluya también,
    en el mismo fichero, la ruta relativa literal del documento (para forzar su apertura
    real en vez de operar solo a partir del nombre)."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    policies_folder = repo_path / "context" / "apb" / "policies"
    if not policies_folder.exists():
        return

    procedure_paths: Dict[str, Path] = {
        fp.stem: fp for fp in policies_folder.rglob("PROCEDURE_*.md")
    }
    if not procedure_paths:
        return

    scan_specs = [
        (repo_path / "skills", {"skills/apb-owned", "skills/third_party"}),
        (repo_path / "agents", {"agents"}),
        (repo_path / "workflows", {"workflows"}),
    ]
    checked_any = False
    for folder, folder_keys in scan_specs:
        if not folder.exists():
            continue
        for record in scanned.values():
            if record.folder not in folder_keys:
                continue
            body = record.content
            rel = record.rel_path
            for name, proc_path in procedure_paths.items():
                if name not in body:
                    continue
                checked_any = True
                proc_rel = str(proc_path.relative_to(repo_path)).replace("\\", "/")
                if proc_rel in body:
                    continue  # ruta literal presente: carga explícita asumida
                result.add(ValidationIssue(
                    "ERROR", rel,
                    f"Nombra el procedimiento '{name}' pero no incluye su ruta literal "
                    f"('{proc_rel}') en el mismo fichero. Sin la ruta explícita, el modelo "
                    "puede operar solo a partir del nombre sin abrir nunca el documento "
                    "(check #27, hallazgo Débora 2026-07-06 sobre ARQ-3684)."
                ))

    if checked_any:
        result.add(ValidationIssue(
            "INFO", "scripts/validate_repo.py",
            "Instrucciones de carga de procedimientos (PROCEDURE_*) verificadas (check #27)"
        ))


def validate_agent_skill_provider_wiring(
    repo_path: Path, result: ValidationResult, all_ids: Dict[str, str],
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """28. Skills/providers usados por un agente o subagente pero no
    declarados (hallazgo Débora, 2026-07-06, auditoría posterior al bug de
    ARQ-3684/check #27; formalizado en SCHEMA.md §3.3 el mismo día a
    petición de Débora — 'skills'/'depends_on' pasan de convención informal
    a campo condicional del schema para subagentes).

    Generaliza el check #27: no solo procedimientos, sino cualquier skill o
    provider real que el Prompt de Sistema de un agente/subagente use
    operativamente sin declararlo en 'skills:'/'depends_on:'. Confirmado con
    una auditoría manual: encontró 6 gaps reales repartidos en 4 agentes y 2
    subagentes (apb-qa-anonymize-v1.0, apb-plat-doc-to-markdown-v1.0,
    prov-atlassian-v1.0, prov-ms365-v1.0, prov-azure-cost-v1.0,
    prov-azure-monitor-v1.0, apb-ops-slo-design-v1.0/apb-ops-observability-v1.0).

    Deliberadamente EXCLUIDO: menciones a otros agentes o subagentes (tipo
    'agent'/'subagent'). Son, con alta frecuencia, referencias cruzadas
    legítimas (traspaso de alcance "deriva a X", comparación "a diferencia de
    X", reutilización sin re-parentar "no se duplica el subagente X") y no
    defectos de cableado — incluirlas dispararía falsos positivos sistemáticos,
    confirmado empíricamente durante el diseño de este check."""
    id_token_re = re.compile(
        r"\b(apb-[a-z0-9]+(?:-[a-z0-9]+)*-v\d+\.\d+|"
        r"third-[a-z0-9]+(?:-[a-z0-9]+)*-v\d+\.\d+|"
        r"prov-[a-z0-9]+(?:-[a-z0-9]+)*-v\d+\.\d+)\b"
    )
    prompt_heading_re = re.compile(r"^##\s*.*Prompt de Sistema\s*$", re.MULTILINE)
    flaggable_types = {"skill", "provider"}

    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    scan_folders = ["agents", "subagents"]

    for folder in scan_folders:
        if not (repo_path / folder).exists():
            continue
        for record in scanned.values():
            if record.folder != folder:
                continue
            text = record.content
            rel = record.rel_path
            meta, found = record.metadata, record.found
            if not found:
                continue
            declared = (
                set(meta.get("skills") or [])
                | set(meta.get("subagents") or [])
                | set(meta.get("depends_on") or [])
                | {meta.get("id"), meta.get("parent_agent")}
            )

            heading_match = prompt_heading_re.search(text)
            if not heading_match:
                continue
            fence_match = re.search(r"```(.*?)```", text[heading_match.end():], re.DOTALL)
            if not fence_match:
                continue
            prompt_text = fence_match.group(1)

            mentioned = set(id_token_re.findall(prompt_text))
            for mid in sorted(mentioned):
                if mid in declared:
                    continue
                if all_ids.get(mid) not in flaggable_types:
                    continue  # no existe, o es agent/subagent/workflow/... (referencia cruzada legítima)
                result.add(ValidationIssue(
                    "ERROR", rel,
                    f"El Prompt de Sistema usa '{mid}' ({all_ids[mid]}) pero no está en "
                    "'skills:'/'depends_on:' del frontmatter. Declararlo explícitamente "
                    "(check #28, generalización del hallazgo de ARQ-3684/check #27)."
                ))


# [IA-GEN] Generado por APB AI Framework (admin-workflow-editor) — pendiente revisión humana
# Workflows que aún declaran human_checkpoints en prosa genérica («Validación humana antes de cada fase
# crítica del workflow»): no dicen tras qué agente parar, así que no se pueden migrar automáticamente al formato
# por agente de SCHEMA.md §3.4. Trinquete: esta lista solo puede encogerse — un workflow nuevo o migrado con
# prosa hace fallar el check #30.
KNOWN_WORKFLOWS_WITH_PROSE_CHECKPOINTS: set = set()  # vacío desde 2026-12-15: los 6 se migraron (validado por Débora)

VALID_APPROVAL_MODES = {"checkpoints", "declared", "after_each_agent", "artifact_only", "none"}


def validate_workflow_checkpoints(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """30. human_checkpoints ejecutables (decisión H3, 2026-12-15: aprobaciones «por workflow, estructurado»).

    Mother solo para tras un agente si la entrada de human_checkpoints es su id (o {agent: id}); hasta esta
    fecha los 17 workflows del framework declaraban frases en prosa que nunca activaban nada, sin que nada lo
    avisara. Este check exige que cada entrada nombre un agente de `agents:` del propio workflow, que
    `approval_mode` (si existe) sea un valor conocido, y que `external_approvals` sea una lista de textos.
    Los workflows de KNOWN_WORKFLOWS_WITH_PROSE_CHECKPOINTS quedan como INFO hasta migrarse (trinquete)."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    for record in scanned.values():
        if record.folder != "workflows" or not record.found:
            continue
        meta = record.metadata
        wf_id = str(meta.get("id", "")).strip()
        agents = {str(a).strip() for a in (meta.get("agents") or [])}
        entries = meta.get("human_checkpoints") or []
        if not isinstance(entries, list):
            result.add(ValidationIssue("ERROR", record.rel_path, "human_checkpoints debe ser una lista (check #30)."))
            continue
        prose = []
        for entry in entries:
            if isinstance(entry, dict):
                agent = str(entry.get("agent", "") or "").strip()
                unknown = set(entry) - {"agent", "description", "approver_group"}
                if unknown:
                    result.add(ValidationIssue("ERROR", record.rel_path,
                        f"human_checkpoints: claves no reconocidas {sorted(unknown)} (solo agent/description/approver_group; check #30)."))
                if not agent:
                    result.add(ValidationIssue("ERROR", record.rel_path, "human_checkpoints: entrada sin 'agent' (check #30)."))
                elif agent not in agents:
                    result.add(ValidationIssue("ERROR", record.rel_path,
                        f"human_checkpoints: '{agent}' no está en 'agents:' de este workflow (check #30)."))
            elif str(entry).strip() not in agents:
                prose.append(str(entry).strip())
        if prose:
            short = "; ".join(p[:60] for p in prose)
            if wf_id in KNOWN_WORKFLOWS_WITH_PROSE_CHECKPOINTS:
                result.add(ValidationIssue("INFO", record.rel_path,
                    f"human_checkpoints en prosa pendiente de migrar (trinquete check #30): {short}"))
            else:
                result.add(ValidationIssue("ERROR", record.rel_path,
                    f"human_checkpoints en prosa no ejecutable: «{short}». Usa el id del agente tras el que parar "
                    "({agent, description, approver_group}) o 'external_approvals' si ocurre fuera de Mother "
                    "(SCHEMA.md §3.4, check #30)."))
        elif wf_id in KNOWN_WORKFLOWS_WITH_PROSE_CHECKPOINTS:
            result.add(ValidationIssue("WARNING", record.rel_path,
                "Ya no tiene checkpoints en prosa: quítalo de KNOWN_WORKFLOWS_WITH_PROSE_CHECKPOINTS (trinquete check #30)."))
        mode = meta.get("approval_mode")
        if mode is not None and str(mode).strip().lower() not in VALID_APPROVAL_MODES:
            result.add(ValidationIssue("ERROR", record.rel_path,
                f"approval_mode '{mode}' no válido; usa uno de {sorted(VALID_APPROVAL_MODES)} (check #30)."))
        external = meta.get("external_approvals")
        if external is not None and (not isinstance(external, list) or not all(isinstance(e, str) for e in external)):
            result.add(ValidationIssue("ERROR", record.rel_path, "external_approvals debe ser una lista de textos (check #30)."))

# Deuda conocida a 2026-12-15 (auditoría H1): agentes cuyo «Output Generado» Mother no puede leer
# (encabezado «Salida Principal/Esperada» o sección vacía). Trinquete: solo se permite que esta lista
# DISMINUYA — un agente nuevo sin outputs legibles es WARNING (bloquea --strict); uno de esta lista es
# INFO hasta que se corrija y se retire de aquí.
KNOWN_AGENTS_WITHOUT_PARSEABLE_OUTPUTS: set = set()  # vacío desde 2026-12-15 (estrategia de entregables 11.2)

_OUTPUT_SECTION_NAMES = ("output generado", "outputs generados", "output")
_OUTPUT_TOKENS = {"opcional", "optional", "obligatorio", "required", "elegir-destino",
                  "preguntar-destino", "requiere-aprobacion", "aprobacion-requerida"}
_OUTPUT_KEYS = {"tipo", "destino", "condicion", "condición", "condition", "when", "por-defecto", "default"}


def _mother_sections(body: str) -> List[tuple]:
    """Réplica de MarkdownSections.Split de Mother: encabezados fuera de bloques ```."""
    sections, in_fence, heading, buf = [], False, None, []
    for line in body.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
        m = None if in_fence else re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if m:
            if heading is not None:
                sections.append((heading, "\n".join(buf)))
            heading, buf = m.group(2), []
        else:
            buf.append(line)
    if heading is not None:
        sections.append((heading, "\n".join(buf)))
    return sections


def parse_mother_outputs(content: str) -> List[str]:
    """Bullets de la primera sección «Output Generado» tal y como los lee Mother
    (MarkdownAgentParser.ParseOutputs). Lista vacía = Mother no ve ningún entregable."""
    body = content.split("---", 2)[2] if content.startswith("---") else content
    for heading, text in _mother_sections(body):
        norm = "".join(c for c in heading if c.isalnum() or c == " ").strip().lower()
        if any(norm == n or norm.startswith(n + " ") for n in _OUTPUT_SECTION_NAMES):
            return [l.strip()[2:].strip() for l in text.split("\n")
                    if l.strip().startswith(("- ", "* ")) and l.strip()[2:].strip()]
    return []


def validate_agent_outputs_parseable(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """29. Cada agente debe declarar entregables que Mother pueda leer (auditoría 2026-12-15, H1/H10).

    Mother obtiene los entregables de la sección «📤 Output Generado» y, desde la PR Mother #103,
    se los pasa al modelo con el encabezado exacto que usa para separarlos. Un agente sin esa
    sección (o con «Salida Principal», que Mother no reconoce) entrega un único bloque de texto
    sin estructura. También valida los tokens entre paréntesis de la convención (p. ej. que
    «por-defecto» solo se use junto a «opcional»)."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    for record in scanned.values():
        if record.folder != "agents" or not record.found:
            continue
        agent_id = record.metadata.get("id") or ""
        bullets = parse_mother_outputs(record.content)
        if not bullets:
            known = agent_id in KNOWN_AGENTS_WITHOUT_PARSEABLE_OUTPUTS
            result.add(ValidationIssue(
                "INFO" if known else "WARNING", record.rel_path,
                ("[deuda conocida] " if known else "")
                + "Mother no encuentra ningún entregable: añade una sección «## 📤 Output Generado» con un "
                "bullet por entregable (p. ej. «- Informe (`informe.md`) (tipo: fichero)») — check #29, "
                "ver context/apb/SCHEMA.md §3 «Entregables obligatorios y opcionales»."))
            continue
        if agent_id in KNOWN_AGENTS_WITHOUT_PARSEABLE_OUTPUTS:
            result.add(ValidationIssue(
                "WARNING", record.rel_path,
                "Este agente ya declara entregables legibles: retíralo de "
                "KNOWN_AGENTS_WITHOUT_PARSEABLE_OUTPUTS en scripts/validate_repo.py (check #29)."))
        for bullet in bullets:
            for group in re.findall(r"\(((?:[^()\[\]]|\[[^\]]*\])*)\)", bullet):
                tokens = [t.strip() for t in group.split(",")]
                lowered = [t.lower() for t in tokens]
                recognized = [t for t in lowered
                              if t in _OUTPUT_TOKENS or t.split(":", 1)[0].strip() in _OUTPUT_KEYS]
                if not recognized:
                    continue  # paréntesis de prosa, no de convención
                has_default = any(t.split(":", 1)[0].strip() in ("por-defecto", "default") for t in lowered)
                if has_default and not any(t in ("opcional", "optional") for t in lowered):
                    result.add(ValidationIssue(
                        "WARNING", record.rel_path,
                        f"«por-defecto» sin «opcional» en el entregable «{bullet[:80]}»: un entregable "
                        "obligatorio se genera siempre (check #29)."))
                if "opcional" in lowered and "obligatorio" in lowered:
                    result.add(ValidationIssue(
                        "WARNING", record.rel_path,
                        f"El entregable «{bullet[:80]}» es a la vez «opcional» y «obligatorio» (check #29)."))


# ──────────────────────────────────────────────────────────────────────────
# Checks #31–#34 — revisión de agentes, skills y workflows (2026-12-15, F-02/F-05/F-06/F-08)
# ──────────────────────────────────────────────────────────────────────────
# [IA-GEN] Generado por APB AI Framework (revision-componentes) — pendiente revisión humana
# Réplica de constantes de Mother (Core.Agents/Services/PromptComposer.cs y Backend.Api/appsettings.json
# «Prompts»). ACOPLAMIENTO DELIBERADO: si Mother cambia estos valores, hay que actualizarlos aquí.
MOTHER_MAX_CONTEXT_FILES = 4            # PromptComposer: ContextPathRegex().Matches(...).Distinct().Take(4)
MOTHER_MAX_SKILLS_CHARS = 90_000        # Prompts:MaxSkillsChars
MOTHER_MAX_CHARS_PER_SKILL = 16_000     # Prompts:MaxCharsPerSkill
SKILLS_BUDGET_WARN_RATIO = 0.8          # avisar antes de que Mother degrade skills a «solo índice»
_MOTHER_SKILL_SECTIONS = {"propósito", "objetivo", "trigger", "proceso", "reglas y constraints",
                          "instrucciones", "formato de salida"}
_CONTEXT_PATH_RE = re.compile(r"(?<![\w/])(context/[\w./\-]+\.md)")
_AGENT_ID_RE = re.compile(r"apb-agent-[a-z0-9-]+-v\d+\.\d+")

# Trinquetes (solo pueden encoger). Deuda conocida a 2026-12-15:
# #31 — code-review usa agentes QA y un subagente que la PR #30 retira; se corrige tras fusionarla.
KNOWN_WORKFLOWS_ORDER_MISMATCH: Set[str] = {"apb-wf-code-review-v1.0"}
# #32
# Las de QA (apb-qa-*) esperan a la PR #30; wrap-openspec cita plantillas ADR/SPEC que no existen.
# Las 17 skills de terceros se corrigieron el 2026-12-15 (las approved pasaron a under_review, GOVERNANCE §3.2).
KNOWN_MISSING_CONTEXT_REFS: Set[str] = {"apb-qa-test-plan-v1.0", "apb-qa-test-strategy-v1.0", "wrap-openspec-v1.0"}
KNOWN_AGENTS_OVER_CONTEXT_LIMIT: Set[str] = {
    "apb-agent-compliance-audit-v1.0", "apb-agent-quality-compliance-v1.0", "apb-agent-security-architect-v1.0",
}
# #33
KNOWN_AGENTS_OVER_SKILLS_BUDGET: Set[str] = {"apb-agent-implementer-v1.0"}
# #34 — ficheros de QA pendientes de la PR #30 (no se tocan en paralelo).
KNOWN_STACK_DRIFT: Set[str] = {"apb-qa-contract-testing-v1.0", "apb-qa-unit-test-gen-v1.0"}


def _norm_heading(heading: str) -> str:
    text = "".join(c for c in heading.lower() if c.isalnum() or c in " ").strip()
    return re.sub(r"^\d+\s*", "", re.sub(r"\s+", " ", text))


def _sections_with_level(body: str) -> List[Tuple[int, str, str]]:
    """Como _mother_sections, pero conservando el nivel del encabezado."""
    sections, in_fence, current, buf = [], False, None, []
    for line in body.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
        m = None if in_fence else re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if m:
            if current is not None:
                sections.append((current[0], current[1], "\n".join(buf)))
            current, buf = (len(m.group(1)), m.group(2)), []
        else:
            buf.append(line)
    if current is not None:
        sections.append((current[0], current[1], "\n".join(buf)))
    return sections


def _first_fence(content: str) -> Optional[str]:
    """Réplica de MarkdownSections.ReadFirstFence: ```lang abre anidado, ``` solo cierra."""
    lines = content.split("\n")
    start = next((i for i, l in enumerate(lines) if l.strip().startswith("```")), None)
    if start is None:
        return None
    depth, out = 0, []
    for line in lines[start + 1:]:
        t = line.strip()
        if t.startswith("```"):
            if len(t) > 3:
                depth += 1
            elif depth > 0:
                depth -= 1
            else:
                return "\n".join(out).strip()
        out.append(line)
    return "\n".join(out).strip()


def mother_system_prompt(content: str) -> Optional[str]:
    """Réplica de MarkdownSections.ExtractSystemPrompt: primer bloque ``` de «Prompt de(l) Sistema»."""
    body = content.split("---", 2)[2] if content.startswith("---") else content
    for _level, heading, text in _sections_with_level(body):
        n = _norm_heading(heading)
        if (n.startswith("prompt de sistema") or n.startswith("prompt del sistema")) and "```" in text:
            return _first_fence(text)
    m = re.search(r"(?m)^#{1,6}\s+\S*\s*(?:\d+[.)]\s*)?Prompt\s+de(?:l)?\s+Sistema\s*$", body)
    return _first_fence(body[m.end():]) if m else None


def mother_skill_text(content: str, description: str) -> str:
    """Réplica de PromptComposer.SkillInstructions: prompt, o secciones reconocidas, o descripción."""
    prompt = mother_system_prompt(content)
    if prompt:
        return prompt[:MOTHER_MAX_CHARS_PER_SKILL]
    body = content.split("---", 2)[2] if content.startswith("---") else content
    parts = [text for level, heading, text in _sections_with_level(body)
             if level <= 2 and _norm_heading(heading) in _MOTHER_SKILL_SECTIONS]
    return ("\n".join(parts) or description or "")[:MOTHER_MAX_CHARS_PER_SKILL]


def _skills_by_id(scanned: Dict[str, ComponentRecord]) -> Dict[str, ComponentRecord]:
    return {str(r.metadata.get("id")): r for r in scanned.values()
            if r.found and r.component_type == "skill" and r.metadata.get("id")}


def mother_expanded_skills(agent_meta: Dict, skills: Dict[str, ComponentRecord]) -> List[ComponentRecord]:
    """Réplica de PromptComposer.ExpandDependencies: skills declaradas + sus depends_on (skills) hasta 3 niveles."""
    ordered, seen, queue = [], set(), []
    for sid in agent_meta.get("skills") or []:
        sid = str(sid).strip()
        if sid in skills and sid not in seen:
            seen.add(sid); ordered.append(skills[sid]); queue.append((sid, 0))
    while queue:
        sid, depth = queue.pop(0)
        if depth >= 3:
            continue
        for dep in skills[sid].metadata.get("depends_on") or []:
            dep = str(dep).split("#")[0].strip()
            if dep in skills and dep not in seen:
                seen.add(dep); ordered.append(skills[dep]); queue.append((dep, depth + 1))
    return ordered


def _norm_agent_name(text: str) -> str:
    text = re.sub(r"\([^)]*\)|`[^`]*`", "", text.lower())
    text = re.sub(r"\b(agent|agente)\b", "", text)
    return "".join(c for c in text if c.isalnum())


def workflow_table_agents(content: str, fm_agents: List[str], names: Dict[str, str]) -> Optional[List[str]]:
    """Agentes de la tabla «Agentes Participantes» en su orden, resueltos a ids de agente (por id citado o
    por nombre). Filas que no resuelven (subagentes, personas) se ignoran. None si no hay tabla."""
    body = content.split("---", 2)[2] if content.startswith("---") else content
    for _level, heading, text in _sections_with_level(body):
        if "agentes participantes" not in _norm_heading(heading):
            continue
        rows = [l for l in text.split("\n") if l.strip().startswith("|")][2:]
        # Todos los agentes del catálogo (para detectar filas que faltan en `agents:`); los del propio
        # workflow ganan si dos versiones comparten nombre (QA v1.0/v1.1).
        by_name = {_norm_agent_name(n): a for a, n in names.items() if n}
        by_name.update({_norm_agent_name(names[a]): a for a in fm_agents if names.get(a)})
        resolved: List[str] = []
        for row in rows:
            cells = [c.strip() for c in row.strip().strip("|").split("|")]
            if len(cells) < 2:
                continue
            cell = cells[1]
            ids = _AGENT_ID_RE.findall(cell)
            ids = [i for i in ids if i in fm_agents] or [i for i in ids if i in names]
            agent = ids[0] if ids else by_name.get(_norm_agent_name(cell))
            if agent and agent not in resolved:
                resolved.append(agent)
        return resolved
    return None


def validate_workflow_agent_order(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """31. El orden real de un workflow es el de `agents:` (Mother encadena en ese orden salvo
    `agent_dependencies`). Debe coincidir con la tabla «Agentes Participantes», y los ids de
    `agent_dependencies` deben estar en `agents:` (Mother descarta en silencio los que no casan y el
    paso pasa a ser raíz). Revisión 2026-12-15, F-02/F-09: incident-l2 corría invertido y
    problem-management nunca ejecutaba a Knowledge Manager."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    names = {str(r.metadata.get("id")): str(r.metadata.get("name") or "")
             for r in scanned.values() if r.found and r.folder == "agents"}
    for record in scanned.values():
        if record.folder != "workflows" or not record.found:
            continue
        meta = record.metadata
        wf_id = str(meta.get("id", "")).strip()
        agents = [str(a).strip() for a in (meta.get("agents") or [])]
        deps = meta.get("agent_dependencies") or {}
        if isinstance(deps, dict):
            for key, value in deps.items():
                bad = [str(key)] if str(key) not in agents else []
                bad += [d.strip() for d in str(value or "").split(",") if d.strip() and d.strip() not in agents]
                if bad:
                    result.add(ValidationIssue("ERROR", record.rel_path,
                        f"agent_dependencies cita ids que no están en 'agents:': {bad} (check #31)."))
        table = workflow_table_agents(record.content, agents, names)
        if table is None:
            continue
        ok = table == agents
        known = wf_id in KNOWN_WORKFLOWS_ORDER_MISMATCH
        if not ok:
            short = lambda xs: [x.replace("apb-agent-", "").rsplit("-v", 1)[0] for x in xs]
            result.add(ValidationIssue("INFO" if known else "WARNING", record.rel_path,
                ("[deuda conocida] " if known else "")
                + f"'agents:' {short(agents)} no coincide con la tabla «Agentes Participantes» {short(table)}. "
                "Mother ejecuta en el orden de 'agents:' (check #31)."))
        elif known:
            result.add(ValidationIssue("WARNING", record.rel_path,
                "Orden ya coherente: retíralo de KNOWN_WORKFLOWS_ORDER_MISMATCH (trinquete check #31)."))


def validate_context_references(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """32. Rutas `context/…md` citadas: deben existir, y cada agente no debe citar más de
    MOTHER_MAX_CONTEXT_FILES contando sus skills (Mother carga las primeras y descarta el resto sin
    avisar). Revisión 2026-12-15, F-05."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    for record in scanned.values():
        if not record.found:
            continue
        cid = str(record.metadata.get("id", ""))
        missing = sorted({p for p in _CONTEXT_PATH_RE.findall(record.content) if not (repo_path / p).exists()})
        known = cid in KNOWN_MISSING_CONTEXT_REFS
        if missing:
            result.add(ValidationIssue("INFO" if known else "WARNING", record.rel_path,
                ("[deuda conocida] " if known else "") + f"Cita rutas de contexto inexistentes: {missing} (check #32)."))
        elif known:
            result.add(ValidationIssue("WARNING", record.rel_path,
                "Ya no cita rutas inexistentes: retíralo de KNOWN_MISSING_CONTEXT_REFS (trinquete check #32)."))
    skills = _skills_by_id(scanned)
    for record in scanned.values():
        if record.folder != "agents" or not record.found:
            continue
        cid = str(record.metadata.get("id", ""))
        text = (mother_system_prompt(record.content) or "") + "\n" + "\n".join(
            mother_system_prompt(s.content) or "" for s in mother_expanded_skills(record.metadata, skills))
        refs = list(dict.fromkeys(_CONTEXT_PATH_RE.findall(text)))
        known = cid in KNOWN_AGENTS_OVER_CONTEXT_LIMIT
        if len(refs) > MOTHER_MAX_CONTEXT_FILES:
            result.add(ValidationIssue("INFO" if known else "WARNING", record.rel_path,
                ("[deuda conocida] " if known else "")
                + f"Su prompt y sus skills citan {len(refs)} ficheros de contexto; Mother solo carga "
                f"{MOTHER_MAX_CONTEXT_FILES} y descarta {refs[MOTHER_MAX_CONTEXT_FILES:]} (check #32)."))
        elif known:
            result.add(ValidationIssue("WARNING", record.rel_path,
                "Ya cabe en el límite de contexto: retíralo de KNOWN_AGENTS_OVER_CONTEXT_LIMIT (trinquete check #32)."))


def validate_skills_budget(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """33. Las skills que Mother inyecta a un agente no deben superar el SKILLS_BUDGET_WARN_RATIO de
    MOTHER_MAX_SKILLS_CHARS: por encima del 100 % Mother degrada las últimas a «solo índice» sin avisar.
    Revisión 2026-12-15, F-08."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    skills = _skills_by_id(scanned)
    limit = int(MOTHER_MAX_SKILLS_CHARS * SKILLS_BUDGET_WARN_RATIO)
    for record in scanned.values():
        if record.folder != "agents" or not record.found:
            continue
        cid = str(record.metadata.get("id", ""))
        total = sum(len(mother_skill_text(s.content, str(s.metadata.get("description") or "")))
                    for s in mother_expanded_skills(record.metadata, skills)
                    if str(s.metadata.get("status", "")).strip() != "deprecated")
        known = cid in KNOWN_AGENTS_OVER_SKILLS_BUDGET
        if total > limit:
            result.add(ValidationIssue("INFO" if known else "WARNING", record.rel_path,
                ("[deuda conocida] " if known else "")
                + f"Sus skills ocupan {total:,} de {MOTHER_MAX_SKILLS_CHARS:,} caracteres del presupuesto de Mother "
                f"(aviso a partir de {limit:,}); por encima del total, las últimas pasan a «solo índice» (check #33)."))
        elif known:
            result.add(ValidationIssue("WARNING", record.rel_path,
                "Ya cabe en el presupuesto: retíralo de KNOWN_AGENTS_OVER_SKILLS_BUDGET (trinquete check #33)."))


_STACK_DRIFT_RE = re.compile(r"\.NET (?:8|9)\b|\bAutoMapper\b")
_STACK_DRIFT_ALLOWED = re.compile(r"(?i)legad|legacy|EOL|no AutoMapper|Mapperly|migraci[oó]n de|de \.NET \d+ a")


def validate_stack_versions(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """34. Agentes, subagentes, workflows y skills propias no prescriben versiones de stack distintas de la
    Knowledge Base (§3.1: .NET 10, Mapperly). Se permiten menciones de legado/migración. Revisión
    2026-12-15, F-06."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    for record in scanned.values():
        if not record.found or record.folder not in ("agents", "subagents", "workflows", "skills/apb-owned"):
            continue
        cid = str(record.metadata.get("id", ""))
        hits = [l.strip()[:80] for l in record.content.split("\n")
                if _STACK_DRIFT_RE.search(l) and not _STACK_DRIFT_ALLOWED.search(l)]
        known = cid in KNOWN_STACK_DRIFT
        if hits:
            result.add(ValidationIssue("INFO" if known else "WARNING", record.rel_path,
                ("[deuda conocida] " if known else "")
                + f"Stack desalineado con la Knowledge Base §3.1 (.NET 10, Mapperly): «{hits[0]}»"
                + (f" y {len(hits) - 1} más" if len(hits) > 1 else "") + " (check #34)."))
        elif known:
            result.add(ValidationIssue("WARNING", record.rel_path,
                "Stack ya alineado: retíralo de KNOWN_STACK_DRIFT (trinquete check #34)."))



# [IA-GEN] Generado por APB AI Framework (Claude Code) — pendiente revisión humana
# Check #36 — estado del catálogo de dominios (decisión de Débora 2026-12-17, APB-DOMAIN-CATALOG#2).
_DOMAIN_CATALOG_REF_RE = re.compile(r"(?i)apb-domain-catalog|domain-catalog/|DOMAINS\.md")
DOMAIN_CATALOG_STATUS_MARKER = "ESTADO DEL CATÁLOGO"


def validate_domain_catalog_status_rule(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """36. Todo agente o subagente que consulte el APB Domain Catalog debe incluir la regla
    «ESTADO DEL CATÁLOGO»: solo `approved` es estable; `proposed`/`under_review` sirve para no duplicar,
    nunca como evidencia ni como «ya existe»."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    for record in scanned.values():
        if not record.found or record.folder not in ("agents", "subagents"):
            continue
        if _DOMAIN_CATALOG_REF_RE.search(record.content) and DOMAIN_CATALOG_STATUS_MARKER not in record.content:
            result.add(ValidationIssue("ERROR", record.rel_path,
                "Consulta el APB Domain Catalog sin la regla «ESTADO DEL CATÁLOGO»: debe tratar como estable solo "
                "`status: approved` y citar lo `proposed`/`under_review` como propuesta pendiente (check #36)."))


# [IA-GEN] Generado por APB AI Framework (revision-componentes) — pendiente revisión humana
# Check #35 — versionado (SCHEMA.md §4.1, decisión 2026-12-15, F-10). Trinquetes (solo encogen):
# versiones con sufijo en ficheros de QA que toca la PR #30 abierta.
KNOWN_VERSION_WITH_SUFFIX: Set[str] = {
    "apb-agent-qa-auto-v1.1", "apb-agent-qa-test-author-v1.1", "apb-agent-qa-test-plan-v1.1",
    "apb-agent-quality-compliance-v1.1", "apb-wf-qa-evidence-v1.1",
    "apb-qa-test-strategy-v1.0", "apb-qa-functional-e2e-v1.0",
}
# MAJOR de `version:` distinto del id, anteriores a la regla: requieren fichero -v2.0 y deprecar el v1.0.
KNOWN_VERSION_MAJOR_MISMATCH: Set[str] = {"apb-disc-cosmic-v1.0", "apb-orch-multi-agent-v1.0"}
_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
_MAJOR_RULE_FOLDERS = ("skills/apb-owned", "agents", "subagents", "workflows")


def validate_versioning(
    repo_path: Path, result: ValidationResult,
    scanned: Optional[Dict[str, ComponentRecord]] = None,
):
    """35. `version:` es SemVer sin sufijo (el estado va en `status`) y, en skills APB, agentes, subagentes y
    workflows, su MAJOR coincide con el del id (un cambio incompatible crea fichero -v{major+1}.0)."""
    if scanned is None:
        scanned = scan_components(repo_path, COMPONENT_FOLDERS)
    for record in scanned.values():
        if not record.found:
            continue
        cid = str(record.metadata.get("id", "")).strip()
        version = str(record.metadata.get("version", "")).strip()
        if not cid or not version:
            continue
        m = _SEMVER_RE.match(version)
        known = cid in KNOWN_VERSION_WITH_SUFFIX
        if not m:
            result.add(ValidationIssue("INFO" if known else "WARNING", record.rel_path,
                ("[deuda conocida] " if known else "")
                + f"version '{version}' no es MAJOR.MINOR.PATCH sin sufijo; el estado va en 'status' "
                "(SCHEMA.md §4.1, check #35)."))
            continue
        if known:
            result.add(ValidationIssue("WARNING", record.rel_path,
                "Versión ya sin sufijo: retíralo de KNOWN_VERSION_WITH_SUFFIX (trinquete check #35)."))
        id_major = re.search(r"-v(\d+)\.\d+$", cid)
        if not id_major or record.folder not in _MAJOR_RULE_FOLDERS:
            continue
        known_major = cid in KNOWN_VERSION_MAJOR_MISMATCH
        if m.group(1) != id_major.group(1):
            result.add(ValidationIssue("INFO" if known_major else "WARNING", record.rel_path,
                ("[deuda conocida] " if known_major else "")
                + f"MAJOR de version ({version}) distinto del id ({cid}): un cambio incompatible crea un fichero "
                f"-v{m.group(1)}.0 y depreca el anterior (SCHEMA.md §4.1, check #35)."))
        elif known_major:
            result.add(ValidationIssue("WARNING", record.rel_path,
                "MAJOR ya coherente: retíralo de KNOWN_VERSION_MAJOR_MISMATCH (trinquete check #35)."))


def validate_catalog(repo_path: Path, result: ValidationResult, all_ids: Dict[str, str]):
    catalog_path = repo_path / "catalog" / "CATALOG.md"
    if not catalog_path.exists():
        result.add(ValidationIssue("WARNING", "catalog/CATALOG.md", "Catálogo no encontrado"))
        return
    content = catalog_path.read_text(encoding="utf-8")
    missing = [cid for cid in all_ids if cid not in content]
    if missing:
        result.add(ValidationIssue(
            "WARNING", "catalog/CATALOG.md",
            f"{len(missing)} IDs existen en el repo pero no aparecen en el catálogo "
            f"(ejecute scripts/generate_catalog.py para regenerarlo)."
        ))
    result.add(ValidationIssue("INFO", "catalog/CATALOG.md", "Catálogo presente"))


# ──────────────────────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────────────────────

def is_policy_exempt_warning(issue: ValidationIssue) -> bool:
    """Warnings que representan una política de gobernanza deliberada
    (GOVERNANCE.md §4.2), no un defecto: 'source_commit: unverified' para
    skills/wrappers de terceros sin acceso de red para verificar el SHA real.
    --strict no debe fallar por estos; cualquier otro warning sí debe
    seguir bloqueando. Decisión de Debora, Sesión 7."""
    return issue.message.startswith("source_commit pendiente de verificar")


def main():
    # En Windows la consola por defecto es cp1252 y rompe al imprimir emojis
    # (📁, ⛔, ✅…). Forzamos UTF-8 en stdout/stderr para que el validador
    # funcione igual en local (Windows) y en CI (Linux). Best-effort: si el
    # stream no soporta reconfigure (p. ej. está redirigido), se ignora.
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(description="Validador del APB AI Framework")
    parser.add_argument("--path", type=str, default=".", help="Ruta al repositorio")
    parser.add_argument(
        "--strict", action="store_true",
        help="Warnings cuentan como error, EXCEPTO 'source_commit: unverified' "
             "(política de gobernanza deliberada, ver GOVERNANCE.md §4.2)."
    )
    args = parser.parse_args()

    repo_path = Path(args.path).resolve()
    if not repo_path.exists():
        print(f"❌ ERROR: la ruta '{repo_path}' no existe.")
        sys.exit(1)

    print("=" * 70)
    print("  APB AI FRAMEWORK — Validador de Repositorio")
    print("=" * 70)
    print(f"📁 Ruta: {repo_path}")
    print(f"🔍 Modo estricto: {'Sí' if args.strict else 'No'}")
    print("-" * 70)

    result = ValidationResult()

    # Único escaneo de disco de todo el run — reutilizado por las funciones de
    # validación que antes releían/reparseaban el mismo frontmatter YAML varias
    # veces cada una (ver discovery/ESTRATEGIA_OPTIMIZACION_TOKENS_2026-07-06.md,
    # Estrategia 1). Cada función sigue aceptando scanned=None para uso aislado
    # (p. ej. desde tests o desde otros scripts).
    scanned = scan_components(repo_path, COMPONENT_FOLDERS)

    validate_root_files(repo_path, result)
    validate_folder_structure(repo_path, result)
    all_ids = validate_components(repo_path, result, scanned=scanned)
    validate_references(repo_path, result, all_ids, scanned=scanned)
    validate_no_deprecated_wiring(repo_path, result, scanned=scanned)
    validate_agent_subagent_consistency(repo_path, result, all_ids, scanned=scanned)
    validate_bidirectional_wiring(repo_path, result, scanned=scanned)
    validate_version_drift(repo_path, result, all_ids, scanned=scanned)
    validate_no_circular_dependencies(repo_path, result, all_ids, scanned=scanned)
    validate_harness_cold_start(repo_path, result)
    validate_test_plan_methodology(repo_path, result, scanned=scanned)
    validate_unified_plan_conservation(repo_path, result)
    validate_agnostic_root_routing(repo_path, result)
    validate_execution_and_approval_methodology(repo_path, result)
    validate_execution_report_evidence_methodology(repo_path, result)
    validate_plan_deliverables_exist(repo_path, result, all_ids)
    validate_procedure_load_instructions(repo_path, result, scanned=scanned)
    validate_agent_skill_provider_wiring(repo_path, result, all_ids, scanned=scanned)
    validate_workflow_checkpoints(repo_path, result, scanned=scanned)
    validate_agent_outputs_parseable(repo_path, result, scanned=scanned)
    validate_workflow_agent_order(repo_path, result, scanned=scanned)
    validate_context_references(repo_path, result, scanned=scanned)
    validate_skills_budget(repo_path, result, scanned=scanned)
    validate_stack_versions(repo_path, result, scanned=scanned)
    validate_versioning(repo_path, result, scanned=scanned)
    validate_domain_catalog_status_rule(repo_path, result, scanned=scanned)
    validate_catalog(repo_path, result, all_ids)

    print()
    print("=" * 70)
    print("  RESUMEN DE VALIDACIÓN")
    print("=" * 70)

    if result.warnings:
        print(f"\n⚠️  WARNINGS ({len(result.warnings)}):")
        for issue in result.warnings:
            print(f"   • [{issue.file}] {issue.message}")

    if result.errors:
        print(f"\n❌ ERRORES ({len(result.errors)}):")
        for issue in result.errors:
            line_info = f" (línea {issue.line})" if issue.line > 0 else ""
            print(f"   • [{issue.file}{line_info}] {issue.message}")

    print()
    print("-" * 70)
    print(f"   Total: {len(result.errors)} errores, {len(result.warnings)} warnings, "
          f"{len(result.infos)} infos ({len(all_ids)} componentes con ID detectados)")

    blocking_warnings = [w for w in result.warnings if not is_policy_exempt_warning(w)]
    exempt_count = len(result.warnings) - len(blocking_warnings)
    if exempt_count and args.strict:
        print(f"\nℹ️  {exempt_count} warning(s) de 'source_commit: unverified' excluidos "
              f"del modo estricto (política deliberada, GOVERNANCE.md §4.2).")

    # Destacar por separado los warnings que SÍ hacen fallar el modo estricto.
    # Sin esto, el único warning bloqueante queda enterrado entre decenas de
    # warnings exentos de 'source_commit', y "0 errores" se lee erróneamente
    # como éxito. El criterio canónico de éxito es el exit code / este bloque,
    # NO el conteo de 'errores'.
    if args.strict and blocking_warnings:
        print()
        print("-" * 70)
        print(f"  ⛔ WARNINGS BLOQUEANTES EN MODO ESTRICTO ({len(blocking_warnings)}):")
        print("     (NO exentos — causan el fallo aunque 'errores' sea 0)")
        for issue in blocking_warnings:
            line_info = f" (línea {issue.line})" if issue.line > 0 else ""
            print(f"   • [{issue.file}{line_info}] {issue.message}")

    # 19. Lista consolidada de gaps documentados (pendientes de crear)
    pending_gaps = [i for i in result.infos if i.message.startswith("Gap documentado:")]
    if pending_gaps:
        print()
        print("-" * 70)
        print(f"  📋 PENDIENTES DETECTADOS ({len(pending_gaps)} gaps documentados con '(pendiente)'/'(planificado)'):")
        seen_gaps = set()
        for issue in pending_gaps:
            gap_id = issue.message.replace("Gap documentado: ", "").replace(" marcado como pendiente de crear.", "").strip("'")
            if gap_id not in seen_gaps:
                seen_gaps.add(gap_id)
                print(f"   • {gap_id}  ← referenciado en [{issue.file}]")
        print("  (Crear estos componentes cuando estén disponibles para eliminar los gaps)")

    if result.has_errors or (args.strict and blocking_warnings):
        print("\n❌ VALIDACIÓN FALLIDA.")
        sys.exit(1)
    else:
        print("\n✅ VALIDACIÓN EXITOSA.")
        sys.exit(0)


if __name__ == "__main__":
    main()
