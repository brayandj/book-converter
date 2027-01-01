import argparse
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
TERM = re.compile(r"@[A-Za-z]+|\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+\b")
NON_ALPHANUMERIC = re.compile(r"[^a-z0-9]")
GENERATED_FOLDERS = ("Subrayados", "tarjetas", "_plantillas")
GENERATED_FILES = ("Diagnostico.md",)
DEFAULT_MINIMUM_MENTIONS = 2
MINIMUM_MOC_CONCEPTS = 3
MAXIMUM_LISTED_PAGES = 5


def key_of(name):
    return NON_ALPHANUMERIC.sub("", name.lower())


@dataclass
class Diagnosis:
    concepts: list = field(default_factory=list)
    mocs: list = field(default_factory=list)
    orphans: list = field(default_factory=list)
    dead_ends: list = field(default_factory=list)
    outside_mocs: list = field(default_factory=list)
    thin_mocs: list = field(default_factory=list)
    gaps: list = field(default_factory=list)


class VaultLinks:
    def __init__(self, vault, excluded):
        self.outgoing = {}
        self.names = {}
        # Resolved so that a relative --estudio still matches an absolute vault, and the reverse.
        excluded = {item.resolve() for item in excluded}
        for path in sorted(vault.rglob("*.md")):
            relative = path.relative_to(vault)
            resolved = path.resolve()
            if any(part.startswith(".") for part in relative.parts) or excluded & {resolved, *resolved.parents}:
                continue
            self.names[key_of(path.stem)] = path.stem
            targets = {key_of(match) for match in WIKILINK.findall(path.read_text(encoding="utf8"))}
            self.outgoing[key_of(path.stem)] = targets - {key_of(path.stem)}

    def inbound(self, name):
        key = key_of(name)
        return [source for source, targets in self.outgoing.items() if key in targets and source != key]


class GraphAnalyzer:
    def analyze(self, vault, concepts_folder, mocs_folder, highlights_path, minimum_mentions, excluded):
        links = VaultLinks(vault, excluded)
        concepts = sorted(path.stem for path in concepts_folder.rglob("*.md")) if concepts_folder.exists() else []
        mocs = sorted(path.stem for path in mocs_folder.rglob("*.md")) if mocs_folder.exists() else []
        diagnosis = Diagnosis(concepts=concepts, mocs=mocs)
        moc_keys = {key_of(name) for name in mocs}
        concept_keys = {key_of(name) for name in concepts}
        for name in concepts:
            if not links.inbound(name):
                diagnosis.orphans.append(name)
            if not links.outgoing.get(key_of(name)):
                diagnosis.dead_ends.append(name)
            if not any(source in moc_keys for source in links.inbound(name)):
                diagnosis.outside_mocs.append(name)
        for name in mocs:
            linked = links.outgoing.get(key_of(name), set()) & concept_keys
            if len(linked) < MINIMUM_MOC_CONCEPTS:
                diagnosis.thin_mocs.append((name, len(linked)))
        diagnosis.gaps = self._gaps(highlights_path, concept_keys, minimum_mentions)
        return diagnosis

    def _gaps(self, highlights_path, concept_keys, minimum_mentions):
        if not highlights_path or not highlights_path.exists():
            return []
        mentions = {}
        for item in json.loads(highlights_path.read_text(encoding="utf8"))["highlights"]:
            for term in set(TERM.findall(item["text"])):
                entry = mentions.setdefault(term, {"count": 0, "pages": set()})
                entry["count"] += 1
                if item["page"]:
                    entry["pages"].add(item["page"])
        gaps = [
            (term, entry["count"], sorted(entry["pages"])[:MAXIMUM_LISTED_PAGES])
            for term, entry in mentions.items()
            if entry["count"] >= minimum_mentions and key_of(term) not in concept_keys
        ]
        return sorted(gaps, key=lambda gap: (-gap[1], gap[0]))


class DiagnosisReport:
    def render(self, diagnosis):
        lines = [
            "# Diagnóstico del grafo",
            "",
            f"Conceptos: {len(diagnosis.concepts)} | MOC: {len(diagnosis.mocs)}",
            "",
        ]
        lines += self._list("Conceptos sin enlaces entrantes (huérfanos)", [f"[[{name}]]" for name in diagnosis.orphans])
        lines += self._list("Conceptos sin enlaces salientes (callejones sin salida)", [f"[[{name}]]" for name in diagnosis.dead_ends])
        lines += self._list("Conceptos que ningún MOC enlaza", [f"[[{name}]]" for name in diagnosis.outside_mocs])
        lines += self._list("MOC con pocos conceptos", [f"[[{name}]] ({count} conceptos)" for name, count in diagnosis.thin_mocs])
        lines += ["## Brechas: términos subrayados sin nota de concepto", ""]
        if diagnosis.gaps:
            lines += ["| Término | Subrayados | Páginas |", "|---|---|---|"]
            lines += [f"| `{term}` | {count} | {', '.join(map(str, pages))} |" for term, count, pages in diagnosis.gaps]
        else:
            lines.append("Ninguna.")
        return "\n".join(lines) + "\n"

    def _list(self, title, items):
        lines = [f"## {title}", ""]
        lines += [f"- {item}" for item in items] if items else ["Ninguno."]
        return lines + [""]


def build_parser():
    parser = argparse.ArgumentParser(description="Detecta huecos de aprendizaje a partir de enlaces y subrayados")
    parser.add_argument("bobeda", type=Path)
    parser.add_argument("--estudio", type=Path, help="Carpeta de estudio (por defecto <bóveda>/Estudio)")
    parser.add_argument("--minimo", type=int, default=DEFAULT_MINIMUM_MENTIONS, help="Subrayados mínimos para considerar un término")
    return parser


def main(argv=None):
    options = build_parser().parse_args(argv)
    study = options.estudio or options.bobeda / "Estudio"
    excluded = [study / name for name in GENERATED_FOLDERS + GENERATED_FILES]
    diagnosis = GraphAnalyzer().analyze(
        options.bobeda, study / "Conceptos", study / "MOC", study / "Subrayados.json", options.minimo, excluded
    )
    report = study / "Diagnostico.md"
    report.write_text(DiagnosisReport().render(diagnosis), encoding="utf8")
    print(f"Conceptos: {len(diagnosis.concepts)} | huérfanos: {len(diagnosis.orphans)} | sin MOC: {len(diagnosis.outside_mocs)} | brechas: {len(diagnosis.gaps)} -> {report}")


if __name__ == "__main__":
    main()
