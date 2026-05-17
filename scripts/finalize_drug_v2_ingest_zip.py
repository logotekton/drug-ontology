from __future__ import annotations

import json
import zipfile
from pathlib import Path


ROOT = Path(r"C:\Logotekton\Localdata\12.drug_chemical_action_ontology_v2_20260517")
ZIP_PATH = ROOT / "05_zip" / "drug_chemical_action_ontology_v2_20260517.zip"


def main() -> None:
    summary = json.loads((ROOT / "opencrab" / "compatible_ingest_summary.json").read_text(encoding="utf-8"))
    status = {
        "ingested_to_opencrab": bool(summary["ingest"]["passed"]),
        "nodes_ingested": summary["ingest"]["node_receipts"],
        "edges_ingested": summary["ingest"]["edge_receipts"],
        "error_count": summary["ingest"]["error_count"],
        "compatible_package": summary["compatible_package"],
        "note": "Original rich relations were mapped to OpenCrab allowed concept relations; original_relation is preserved on edge properties.",
    }
    (ROOT / "04_reports" / "opencrab_ingest_status.json").write_text(
        json.dumps(status, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (ROOT / "04_reports" / "opencrab_ingest_status.md").write_text(
        "\n".join([
            "# OpenCrab Ingest Status",
            "",
            f"- Ingested to OpenCrab: {status['ingested_to_opencrab']}",
            f"- Nodes ingested: {status['nodes_ingested']}",
            f"- Edges ingested: {status['edges_ingested']}",
            f"- Error count: {status['error_count']}",
            f"- Compatible package: `{status['compatible_package']}`",
            "",
            status["note"],
            "",
        ]),
        encoding="utf-8",
    )
    ZIP_PATH.unlink(missing_ok=True)
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in ROOT.rglob("*"):
            if path.is_file() and path != ZIP_PATH:
                zf.write(path, path.relative_to(ROOT))
    status["zip_path"] = str(ZIP_PATH)
    status["zip_bytes"] = ZIP_PATH.stat().st_size
    print(json.dumps(status, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
