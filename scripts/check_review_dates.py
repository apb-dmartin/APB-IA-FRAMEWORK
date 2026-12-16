#!/usr/bin/env python3
"""
check_review_dates.py — Detecta componentes con review_date vencido.

Recorre todos los componentes del repositorio, compara su 'review_date'
con la fecha actual y genera un listado de los que superan el umbral
de días indicado. Usado por la GitHub Action review-reminder.yml.

Semántica (decisión 2026-12-15, revisión de componentes F-11): `review_date` es la fecha de la
ÚLTIMA revisión. Hay dos umbrales:
  - --days (180): núcleo que Mother ejecuta directamente, es decir, los workflows y sus agentes.
  - --days-unused (365): el resto (skills, subagentes, providers, agentes sueltos, terceros...).
Así la issue mensual prioriza lo que se ejecuta en lugar de listar ~290 componentes sellados en
bloque en junio de 2026.

Uso:
    python scripts/check_review_dates.py --days 180
    python scripts/check_review_dates.py --days 180 --output stale.txt
    python scripts/check_review_dates.py --days 180 --path /ruta/repo
"""

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

try:
    import yaml
except ImportError:
    print("ERROR: PyYAML no instalado. Ejecutar: pip install pyyaml")
    sys.exit(1)

COMPONENT_FOLDERS = [
    "skills/apb-owned",
    "skills/third_party",
    "agents",
    "subagents",
    "workflows",
    "providers",
    "wrappers",
    "adapters",
]


def parse_frontmatter(content: str):
    if not content.startswith("---"):
        return None
    end = content.find("\n---", 3)
    if end == -1:
        return None
    try:
        return yaml.safe_load(content[3:end])
    except yaml.YAMLError:
        return None


def iter_md_files(folder: Path):
    if not folder.exists():
        return
    for f in sorted(folder.rglob("*.md")):
        if ".git" not in f.parts and "_templates" not in f.parts:
            yield f


def collect_components(repo: Path):
    """Devuelve {id: (rel_path, metadata)} de todas las carpetas de componentes."""
    comps = {}
    for folder_rel in COMPONENT_FOLDERS:
        for filepath in iter_md_files(repo / folder_rel):
            meta = parse_frontmatter(filepath.read_text(encoding="utf-8", errors="replace"))
            if isinstance(meta, dict) and meta.get("id"):
                comps[str(meta["id"])] = (str(filepath.relative_to(repo)), meta)
    return comps


def in_use_ids(comps) -> set:
    """Núcleo que Mother ejecuta directamente: los workflows y los agentes que orquestan."""
    used = set()
    for cid, (rel, meta) in comps.items():
        if rel.startswith("workflows"):
            used.add(cid)
            used.update(str(a).strip() for a in meta.get("agents") or [])
    return used


def find_stale(repo: Path, days: int, days_unused: int, today: date):
    comps = collect_components(repo)
    used = in_use_ids(comps)
    stale = []
    for comp_id, (rel, meta) in comps.items():
        review_raw = meta.get("review_date")
        if not review_raw:
            continue
        try:
            review_dt = review_raw if isinstance(review_raw, date) else \
                datetime.strptime(str(review_raw), "%Y-%m-%d").date()
        except ValueError:
            continue
        in_use = comp_id in used
        delta = (today - review_dt).days
        if delta >= (days if in_use else days_unused):
            stale.append((in_use, delta, comp_id, rel, str(review_raw)))
    stale.sort(key=lambda s: (not s[0], -s[1], s[2]))
    return stale


def render(stale, days: int, days_unused: int, today: date) -> str:
    if not stale:
        return ""
    used = [s for s in stale if s[0]]
    unused = [s for s in stale if not s[0]]
    lines = [
        "## Componentes con `review_date` vencido\n",
        f"_Generado automáticamente — {today.isoformat()}_\n\n",
        f"- **Workflows y sus agentes** (≥{days} días): {len(used)}\n",
        f"- **Resto del catálogo** (≥{days_unused} días): {len(unused)}\n\n",
    ]
    for title, rows in (("Workflows y sus agentes (prioridad)", used), ("Resto del catálogo", unused)):
        if not rows:
            continue
        lines += [f"### {title}\n\n", "| Días | ID | Fichero | review_date |\n", "|---|---|---|---|\n"]
        lines += [f"| {d} | `{cid}` | `{rel}` | {rv} |\n" for _u, d, cid, rel, rv in rows]
        lines.append("\n")
    lines.append(f"**Total:** {len(stale)} componente(s) con revisión pendiente.\n")
    return "".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Detecta componentes con review_date vencido")
    parser.add_argument("--days", type=int, default=180,
                        help="Umbral en días para workflows y sus agentes (default: 180)")
    parser.add_argument("--days-unused", type=int, default=365,
                        help="Umbral en días para el resto del catálogo (default: 365)")
    parser.add_argument("--path", type=str, default=".",
                        help="Ruta al repositorio (default: .)")
    parser.add_argument("--output", type=str, default=None,
                        help="Fichero de salida (default: stdout)")
    parser.add_argument("--today", type=str, default=None,
                        help="Fecha de referencia AAAA-MM-DD (simulación; default: hoy)")
    args = parser.parse_args()

    repo = Path(args.path).resolve()
    today = datetime.strptime(args.today, "%Y-%m-%d").date() if args.today else date.today()
    stale = find_stale(repo, args.days, args.days_unused, today)
    output = render(stale, args.days, args.days_unused, today)

    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        print(f"✅ {len(stale)} componente(s) vencido(s). Resultado en: {args.output}")
    else:
        if output:
            print(output)
        else:
            print(f"✅ Sin componentes vencidos (umbrales: {args.days}/{args.days_unused} días).")

    sys.exit(0)


if __name__ == "__main__":
    main()
