from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(r"C:\Logotekton\Localdata\12.drug_chemical_action_ontology_v2_20260517")
OPENCRAB_ROOT = Path(r"C:\Logotekton\OpenCrab")
SOURCE_PACKAGE = ROOT / "opencrab" / "promotion_package.json"
COMPAT_PACKAGE = ROOT / "opencrab" / "promotion_package_opencrab_compatible.json"
DRY_RUN_REPORT = ROOT / "opencrab" / "compatible_dry_run_report.json"
INGEST_REPORT = ROOT / "opencrab" / "compatible_ingest_report.json"
SUMMARY_PATH = ROOT / "opencrab" / "compatible_ingest_summary.json"
NOW = datetime.now(timezone.utc).isoformat()

sys.path.insert(0, str(OPENCRAB_ROOT))
sys.path.insert(0, str(OPENCRAB_ROOT / "crabharness"))

ALLOWED_RELATIONS = {"depends_on", "influences", "part_of", "related_to", "subclass_of"}

RELATION_MAP = {
    "SOURCED_FROM": "related_to",
    "MANUFACTURED_BY": "related_to",
    "HAS_DOSAGE_FORM": "part_of",
    "HAS_ACTIVE_INGREDIENT": "part_of",
    "HAS_CHEMICAL_PROFILE": "related_to",
    "SUPPORTED_BY_EVIDENCE": "related_to",
    "NORMALIZED_TO_RXCUI": "related_to",
    "HAS_PHARMACOLOGIC_CLASS": "related_to",
    "ACTS_THROUGH": "depends_on",
    "INDICATED_FOR": "influences",
    "HAS_THERAPEUTIC_EFFECT": "influences",
    "AFFECTS_CONDITION": "influences",
    "TARGETS_OR_MODULATES": "influences",
    "MAY_CAUSE": "influences",
    "HAS_CONTRAINDICATION": "related_to",
    "HAS_WARNING": "related_to",
    "HAS_INTERACTION": "related_to",
}


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def compatible_package() -> dict[str, Any]:
    source = json.loads(SOURCE_PACKAGE.read_text(encoding="utf-8"))
    mapped_edges = []
    relation_counts: Counter[str] = Counter()
    for edge in source.get("edges", []):
        original = edge.get("relation", "related_to")
        mapped = RELATION_MAP.get(original, "related_to")
        props = dict(edge.get("properties", {}))
        props["original_relation"] = original
        props["opencrab_relation"] = mapped
        props["compatibility_note"] = "Mapped to OpenCrab concept relation grammar; original relation preserved in properties."
        props.setdefault("compat_created_at", NOW)
        mapped_edge = dict(edge)
        mapped_edge["relation"] = mapped
        mapped_edge["properties"] = props
        mapped_edges.append(mapped_edge)
        relation_counts[mapped] += 1

    compat = dict(source)
    compat["package_id"] = f"{source.get('package_id', 'drug_v2')}_opencrab_compatible"
    compat["run_id"] = f"compatible_ingest_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    compat["edges"] = mapped_edges
    compat.setdefault("claim_refs", [])
    compat["claim_refs"] = list(compat["claim_refs"]) + [
        "Edges mapped to OpenCrab allowed concept relations; original domain relation retained as edge.properties.original_relation."
    ]
    write_json(COMPAT_PACKAGE, compat)
    write_json(ROOT / "opencrab" / "relation_mapping_report.json", {
        "created_at": NOW,
        "source_package": str(SOURCE_PACKAGE),
        "compatible_package": str(COMPAT_PACKAGE),
        "allowed_relations": sorted(ALLOWED_RELATIONS),
        "relation_map": RELATION_MAP,
        "mapped_relation_counts": dict(relation_counts),
        "edge_count": len(mapped_edges),
    })
    return compat


def compact_result(result: dict[str, Any]) -> dict[str, Any]:
    errors = result.get("errors", [])
    return {
        "node_receipts": len(result.get("node_receipts", [])),
        "edge_receipts": len(result.get("edge_receipts", [])),
        "error_count": len(errors),
        "errors_sample": errors[:10],
        "passed": len(errors) == 0,
    }


def main() -> None:
    from crabharness.apply import apply_promotion_package  # type: ignore

    compat = compatible_package()
    dry_run = apply_promotion_package(COMPAT_PACKAGE, dry_run=True)
    write_json(DRY_RUN_REPORT, dry_run)
    ingest = apply_promotion_package(COMPAT_PACKAGE, dry_run=False)
    write_json(INGEST_REPORT, ingest)
    summary = {
        "created_at": NOW,
        "source_package": str(SOURCE_PACKAGE),
        "compatible_package": str(COMPAT_PACKAGE),
        "nodes_in_package": len(compat.get("nodes", [])),
        "edges_in_package": len(compat.get("edges", [])),
        "dry_run": compact_result(dry_run),
        "ingest": compact_result(ingest),
    }
    write_json(SUMMARY_PATH, summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
