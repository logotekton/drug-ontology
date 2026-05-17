from __future__ import annotations

import csv
import http.client
import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(r"C:\Logotekton\Localdata\12.drug_chemical_action_ontology_v2_20260517")
PACK_ID = "drug_chemical_action_ontology_v2_20260517"
OPENCRAB_ROOT = Path(r"C:\Logotekton\OpenCrab")
NOW = datetime.now(timezone.utc).isoformat()

MIN_NODES = 2_000
MAX_NODES = 5_000
MAX_EDGES = 20_000
OPENFDA_PAGE_LIMIT = 100
OPENFDA_TARGET_LABELS = 320
RXNORM_LOOKUP_LIMIT = 420
PUBCHEM_LOOKUP_LIMIT = 120

OPENFDA_BASE = "https://api.fda.gov/drug/label.json"
RXNORM_BASE = "https://rxnav.nlm.nih.gov/REST"
PUBCHEM_PROPS = (
    "MolecularFormula,MolecularWeight,CanonicalSMILES,InChIKey,"
    "XLogP,HBondDonorCount,HBondAcceptorCount,TPSA,Complexity"
)
LICENSE_NOTE = "Official public API source; verify source terms before clinical or commercial redistribution."
MEDICAL_SAFETY_NOTE = (
    "Ontology and retrieval artifact only. Not medical advice, not a prescribing system, "
    "and not a substitute for professional clinical review."
)

sys.path.insert(0, str(OPENCRAB_ROOT))
sys.path.insert(0, str(OPENCRAB_ROOT / "crabharness"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def slug(value: str, max_len: int = 96) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", str(value).strip().lower()).strip("_")
    return cleaned[:max_len] or "unknown"


def normalize_name(value: str) -> str:
    text = re.sub(r"\[[^\]]+\]|\([^\)]*\)", " ", value or "")
    text = re.sub(
        r"\b(tablets?|capsules?|injections?|solution|cream|gel|ointment|oral|topical|usp|extended release|delayed release)\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\s+", " ", text).strip(" -;,.")
    return text.title()


def first_list(value: Any) -> str:
    if isinstance(value, list) and value:
        return str(value[0])
    if isinstance(value, str):
        return value
    return ""


def list_value(value: Any, limit: int = 12) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()][:limit]
    if isinstance(value, str) and value.strip():
        return [value]
    return []


def compact_text(value: str, limit: int = 950) -> str:
    return re.sub(r"\s+", " ", value or "").strip()[:limit]


def fetch_json(url: str, timeout: int = 40) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "CodexDrugOntologyBuilder/2.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def safe_fetch_json(url: str, timeout: int = 30) -> Any | None:
    try:
        return fetch_json(url, timeout=timeout)
    except (
        urllib.error.HTTPError,
        urllib.error.URLError,
        TimeoutError,
        http.client.RemoteDisconnected,
        ConnectionError,
        json.JSONDecodeError,
    ):
        return None


class Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, dict[str, Any]] = {}
        self.edges: dict[tuple[str, str, str], dict[str, Any]] = {}

    def node(self, node_id: str, labels: list[str], **props: Any) -> str:
        clean = {k: v for k, v in props.items() if v not in (None, "", [], {})}
        clean.setdefault("retrieved_at", NOW)
        clean.setdefault("license_note", LICENSE_NOTE)
        if node_id in self.nodes:
            existing = self.nodes[node_id]
            existing["labels"] = sorted(set(existing["labels"]) | set(labels))
            for key, value in clean.items():
                existing["properties"].setdefault(key, value)
            return node_id
        self.nodes[node_id] = {"id": node_id, "labels": labels, "properties": clean}
        return node_id

    def edge(self, source_id: str, relation: str, target_id: str, **props: Any) -> None:
        if source_id not in self.nodes or target_id not in self.nodes:
            return
        clean = {k: v for k, v in props.items() if v not in (None, "", [], {})}
        clean.setdefault("retrieved_at", NOW)
        clean.setdefault("license_note", LICENSE_NOTE)
        clean.setdefault("confidence", 0.7)
        key = (source_id, relation, target_id)
        if key in self.edges:
            for prop_key, value in clean.items():
                self.edges[key]["properties"].setdefault(prop_key, value)
            return
        self.edges[key] = {"source": source_id, "relation": relation, "target": target_id, "properties": clean}


def openfda_url(skip: int) -> str:
    params = {
        "search": "_exists_:openfda.generic_name AND _exists_:openfda.brand_name",
        "limit": str(OPENFDA_PAGE_LIMIT),
        "skip": str(skip),
    }
    return f"{OPENFDA_BASE}?{urllib.parse.urlencode(params)}"


def fetch_openfda_labels() -> list[dict[str, Any]]:
    labels: list[dict[str, Any]] = []
    seen: set[str] = set()
    for skip in range(0, OPENFDA_TARGET_LABELS + OPENFDA_PAGE_LIMIT, OPENFDA_PAGE_LIMIT):
        data = safe_fetch_json(openfda_url(skip), timeout=45)
        if not data:
            continue
        for item in data.get("results", []):
            openfda = item.get("openfda", {})
            key = (
                first_list(openfda.get("spl_id"))
                or first_list(openfda.get("application_number"))
                or f"{first_list(openfda.get('generic_name'))}|{first_list(openfda.get('brand_name'))}|{first_list(openfda.get('manufacturer_name'))}"
            )
            if key and key not in seen:
                seen.add(key)
                labels.append(item)
            if len(labels) >= OPENFDA_TARGET_LABELS:
                return labels
        time.sleep(0.2)
    return labels


def split_ingredients(generic: str) -> list[str]:
    generic = re.sub(r"\b(and|with)\b", ";", generic, flags=re.IGNORECASE)
    parts = re.split(r"[;/,+]", generic)
    result: list[str] = []
    for part in parts:
        name = normalize_name(part)
        if 3 <= len(name) <= 80 and name.lower() not in {x.lower() for x in result}:
            result.append(name)
    return result[:5] or [normalize_name(generic)]


def fetch_rxnorm(name: str) -> dict[str, Any] | None:
    encoded = urllib.parse.quote(name)
    url = f"{RXNORM_BASE}/rxcui.json?name={encoded}&search=2"
    data = safe_fetch_json(url, timeout=20)
    ids = ((data or {}).get("idGroup") or {}).get("rxnormId") or []
    if not ids:
        return None
    rxcui = str(ids[0])
    props = safe_fetch_json(f"{RXNORM_BASE}/rxcui/{rxcui}/properties.json", timeout=20) or {}
    return {"rxcui": rxcui, "properties": props.get("properties", {})}


def fetch_pubchem(name: str) -> dict[str, Any] | None:
    encoded = urllib.parse.quote(name)
    url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{encoded}/property/{PUBCHEM_PROPS}/JSON"
    data = safe_fetch_json(url, timeout=25)
    props = ((data or {}).get("PropertyTable") or {}).get("Properties") or []
    return props[0] if props else None


SECTION_MAP = {
    "indications_and_usage": "IndicationAndEffect",
    "mechanism_of_action": "MechanismOfAction",
    "clinical_pharmacology": "MechanismOfAction",
    "adverse_reactions": "SafetyProfile",
    "contraindications": "SafetyProfile",
    "warnings": "SafetyProfile",
    "boxed_warning": "SafetyProfile",
    "drug_interactions": "SafetyProfile",
}


ADVERSE_VOCAB = [
    "nausea", "vomiting", "headache", "dizziness", "rash", "diarrhea", "constipation", "fatigue",
    "somnolence", "insomnia", "bleeding", "hypotension", "hypertension", "hepatotoxicity",
    "renal impairment", "anaphylaxis", "hypoglycemia", "hyperglycemia", "infection", "abdominal pain",
    "dyspnea", "edema", "palpitations", "seizure", "arrhythmia", "thrombosis", "stroke", "depression",
    "suicidal ideation", "liver injury", "kidney injury", "pancreatitis",
]

TARGET_PATTERNS = {
    "receptor": r"\b([A-Za-z0-9 -]{2,40} receptor)s?\b",
    "enzyme": r"\b(CYP[0-9A-Z]+|cyclooxygenase|kinase|protease|polymerase|transcriptase|enzyme)s?\b",
    "transporter": r"\b([A-Za-z0-9 -]{2,40} transporter|P-glycoprotein|SGLT2|SERT|NET|DAT)\b",
    "pathway": r"\b(coagulation|inflammatory|immune|renin-angiotensin|dopamine|serotonin|prostaglandin|cholesterol) pathway\b",
}


def indication_terms(text: str, max_terms: int = 7) -> list[str]:
    patterns = [
        r"\b(?:treatment|prevention|management|relief|reduction|control) of ([A-Za-z][A-Za-z ,/-]{3,90})",
        r"\bindicated (?:for|as an adjunct for) ([A-Za-z][A-Za-z ,/-]{3,90})",
    ]
    raw: list[str] = []
    for pattern in patterns:
        raw.extend(re.findall(pattern, text or "", flags=re.IGNORECASE))
    terms: list[str] = []
    for value in raw:
        for part in re.split(r",| and | or | in patients| for | with ", value, flags=re.IGNORECASE):
            term = re.sub(r"[^A-Za-z0-9 /-]", "", part).strip(" -/")
            if 4 <= len(term) <= 64 and term.lower() not in {x.lower() for x in terms}:
                terms.append(term.title())
            if len(terms) >= max_terms:
                return terms
    return terms


def adverse_terms(text: str, max_terms: int = 10) -> list[str]:
    low = (text or "").lower()
    return [term.title() for term in ADVERSE_VOCAB if term in low][:max_terms]


def target_terms(text: str, max_terms: int = 6) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for target_type, pattern in TARGET_PATTERNS.items():
        for match in re.findall(pattern, text or "", flags=re.IGNORECASE):
            term = match[0] if isinstance(match, tuple) else match
            term = re.sub(r"\s+", " ", term).strip(" -").title()
            if 3 <= len(term) <= 60 and (target_type, term) not in result:
                result.append((target_type, term))
            if len(result) >= max_terms:
                return result
    return result


def evidence_chunks(label: dict[str, Any], drug_key: str) -> list[dict[str, str]]:
    chunks: list[dict[str, str]] = []
    for section, category in SECTION_MAP.items():
        text = compact_text(first_list(label.get(section)), 1200)
        if text:
            chunks.append({
                "id": f"evidence:{drug_key}:{slug(section)}",
                "section": section,
                "category": category,
                "text": text,
            })
    return chunks


def build_graph(labels: list[dict[str, Any]], rxnorm: dict[str, Any], pubchem: dict[str, Any]) -> tuple[Graph, dict[str, Any]]:
    graph = Graph()
    sources = {
        "openfda": graph.node("source:openfda_drug_label", ["Source"], name="openFDA Drug Label API", url=OPENFDA_BASE, source="openFDA", confidence=1.0),
        "rxnorm": graph.node("source:rxnorm_rxnav_api", ["Source"], name="RxNorm/RxNav API", url=RXNORM_BASE, source="RxNav", confidence=1.0),
        "pubchem": graph.node("source:pubchem_pug_rest", ["Source"], name="PubChem PUG REST", url="https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest", source="PubChem", confidence=1.0),
    }

    class_names = [
        "DrugProduct", "ActiveIngredient", "ChemicalProfile", "RxNormConcept", "MechanismOfAction",
        "TargetOrProcess", "IndicationAndEffect", "SafetyProfile", "EvidenceChunk", "Source",
        "DosageForm", "Manufacturer", "PharmacologicClass",
    ]
    for name in class_names:
        graph.node(f"class:{slug(name)}", ["OntologyClass"], name=name, source="builder", confidence=1.0)

    process_seed = [
        "Absorption", "Distribution", "Metabolism", "Excretion", "Receptor Binding", "Enzyme Inhibition",
        "Transport Modulation", "Immune Modulation", "Anti Inflammatory Effect", "Anticoagulation",
        "Analgesia", "Antihypertensive Effect", "Antimicrobial Activity", "Glucose Regulation",
    ]
    for process in process_seed:
        graph.node(f"target_process:{slug(process)}", ["TargetOrProcess"], name=process, process_type="seed_process", source="builder")

    label_seen_keys: set[str] = set()
    raw_drug_count = 0
    for index, label in enumerate(labels, start=1):
        raw_drug_count += 1
        openfda = label.get("openfda", {})
        generic = normalize_name(first_list(openfda.get("generic_name")) or f"Unknown Generic {index}")
        brand = normalize_name(first_list(openfda.get("brand_name")) or generic)
        route = ", ".join(list_value(openfda.get("route"), 5))
        manufacturer_name = normalize_name(first_list(openfda.get("manufacturer_name")))
        spl_id = first_list(openfda.get("spl_id")) or str(index)
        drug_lookup_key = f"{generic}|{brand}|{route}"
        drug_rx = rxnorm.get(generic.lower()) or rxnorm.get(brand.lower())
        drug_id = f"drug:rxnorm:{drug_rx['rxcui']}" if drug_rx else f"drug:{slug(generic)}:{slug(brand)}:{slug(route, 24)}"
        if drug_id in label_seen_keys:
            continue
        label_seen_keys.add(drug_id)

        drug_node = graph.node(
            drug_id,
            ["DrugProduct"],
            name=brand,
            generic_name=generic,
            brand_name=brand,
            route=route,
            spl_id=spl_id,
            source="openFDA",
            evidence_ref=f"openfda:{spl_id}",
            confidence=0.92,
        )
        graph.edge(drug_node, "SOURCED_FROM", sources["openfda"], source="openFDA", evidence_ref=f"openfda:{spl_id}", confidence=1.0)

        if manufacturer_name:
            manufacturer = graph.node(f"manufacturer:{slug(manufacturer_name)}", ["Manufacturer"], name=manufacturer_name, source="openFDA", confidence=0.85)
            graph.edge(drug_node, "MANUFACTURED_BY", manufacturer, source="openFDA", evidence_ref=f"openfda:{spl_id}", confidence=0.85)

        if route:
            dosage = graph.node(f"dosage:{slug(route)}", ["DosageForm"], name=route, source="openFDA", confidence=0.8)
            graph.edge(drug_node, "HAS_DOSAGE_FORM", dosage, source="openFDA", evidence_ref=f"openfda:{spl_id}", confidence=0.8)

        if drug_rx:
            props = drug_rx.get("properties", {})
            rx_node = graph.node(
                f"rxnorm:{drug_rx['rxcui']}",
                ["RxNormConcept"],
                name=props.get("name") or generic,
                rxcui=drug_rx["rxcui"],
                tty=props.get("tty"),
                synonym=props.get("synonym"),
                source="RxNorm",
                evidence_ref=f"rxnorm:{drug_rx['rxcui']}",
                confidence=0.88,
            )
            graph.edge(drug_node, "NORMALIZED_TO_RXCUI", rx_node, source="RxNorm", evidence_ref=f"rxnorm:{drug_rx['rxcui']}", confidence=0.88)
            graph.edge(rx_node, "SOURCED_FROM", sources["rxnorm"], source="RxNorm", confidence=1.0)

        ingredient_ids: list[str] = []
        for ingredient_name in split_ingredients(generic):
            ing_rx = rxnorm.get(ingredient_name.lower())
            ingredient_id = f"ingredient:{slug(ingredient_name)}"
            ingredient = graph.node(
                ingredient_id,
                ["ActiveIngredient"],
                name=ingredient_name,
                source="openFDA",
                evidence_ref=f"openfda:{spl_id}",
                confidence=0.87,
            )
            ingredient_ids.append(ingredient)
            graph.edge(drug_node, "HAS_ACTIVE_INGREDIENT", ingredient, source="openFDA", evidence_ref=f"openfda:{spl_id}", confidence=0.87)
            if ing_rx:
                props = ing_rx.get("properties", {})
                rx_node = graph.node(
                    f"rxnorm:{ing_rx['rxcui']}",
                    ["RxNormConcept"],
                    name=props.get("name") or ingredient_name,
                    rxcui=ing_rx["rxcui"],
                    tty=props.get("tty"),
                    source="RxNorm",
                    evidence_ref=f"rxnorm:{ing_rx['rxcui']}",
                    confidence=0.9,
                )
                graph.edge(ingredient, "NORMALIZED_TO_RXCUI", rx_node, source="RxNorm", evidence_ref=f"rxnorm:{ing_rx['rxcui']}", confidence=0.9)
                graph.edge(rx_node, "SOURCED_FROM", sources["rxnorm"], source="RxNorm", confidence=1.0)
            pc = pubchem.get(ingredient_name.lower())
            if pc:
                chem = graph.node(
                    f"chemical_profile:pubchem:{pc.get('CID')}",
                    ["ChemicalProfile"],
                    name=ingredient_name,
                    pubchem_cid=pc.get("CID"),
                    molecular_formula=pc.get("MolecularFormula"),
                    molecular_weight=pc.get("MolecularWeight"),
                    canonical_smiles=pc.get("CanonicalSMILES"),
                    inchikey=pc.get("InChIKey"),
                    xlogp=pc.get("XLogP"),
                    tpsa=pc.get("TPSA"),
                    complexity=pc.get("Complexity"),
                    h_bond_donor_count=pc.get("HBondDonorCount"),
                    h_bond_acceptor_count=pc.get("HBondAcceptorCount"),
                    source="PubChem",
                    evidence_ref=f"pubchem:{pc.get('CID')}",
                    confidence=0.94,
                )
                graph.edge(ingredient, "HAS_CHEMICAL_PROFILE", chem, source="PubChem", evidence_ref=f"pubchem:{pc.get('CID')}", confidence=0.94)
                graph.edge(chem, "SOURCED_FROM", sources["pubchem"], source="PubChem", confidence=1.0)

        pharm_values = []
        for field in ["pharm_class_epc", "pharm_class_moa", "pharm_class_cs", "pharm_class_pe"]:
            for value in list_value(openfda.get(field), 4):
                pharm_values.append((field, value))
        for field, value in pharm_values:
            pharm = graph.node(f"pharm_class:{slug(value)}", ["PharmacologicClass"], name=value, class_field=field, source="openFDA", evidence_ref=f"openfda:{spl_id}", confidence=0.88)
            graph.edge(drug_node, "HAS_PHARMACOLOGIC_CLASS", pharm, source="openFDA", evidence_ref=f"openfda:{spl_id}", confidence=0.88)
            if field == "pharm_class_moa":
                moa = graph.node(f"mechanism:{slug(value)}", ["MechanismOfAction"], name=value, source="openFDA", evidence_ref=f"openfda:{spl_id}", confidence=0.84)
                graph.edge(drug_node, "ACTS_THROUGH", moa, source="openFDA", evidence_ref=f"openfda:{spl_id}", confidence=0.84)

        for chunk in evidence_chunks(label, slug(drug_lookup_key, 48)):
            ev = graph.node(
                chunk["id"],
                ["EvidenceChunk"],
                name=f"{brand} {chunk['section']}",
                section=chunk["section"],
                category=chunk["category"],
                text=chunk["text"],
                source="openFDA",
                evidence_ref=f"openfda:{spl_id}:{chunk['section']}",
                confidence=1.0,
            )
            graph.edge(drug_node, "SUPPORTED_BY_EVIDENCE", ev, source="openFDA", evidence_ref=f"openfda:{spl_id}:{chunk['section']}", confidence=1.0)

            if chunk["section"] in {"mechanism_of_action", "clinical_pharmacology"}:
                mech = graph.node(f"mechanism_statement:{slug(generic)}", ["MechanismOfAction"], name=f"{generic} mechanism", summary=compact_text(chunk["text"], 700), source="openFDA", evidence_ref=chunk["id"], confidence=0.78)
                graph.edge(drug_node, "ACTS_THROUGH", mech, source="openFDA", evidence_ref=chunk["id"], confidence=0.78)
                graph.edge(mech, "SUPPORTED_BY_EVIDENCE", ev, source="openFDA", evidence_ref=chunk["id"], confidence=1.0)
                for target_type, term in target_terms(chunk["text"]):
                    target = graph.node(f"target_process:{slug(target_type)}:{slug(term)}", ["TargetOrProcess"], name=term, process_type=target_type, source="openFDA_text", evidence_ref=chunk["id"], confidence=0.62)
                    graph.edge(mech, "TARGETS_OR_MODULATES", target, source="openFDA_text", evidence_ref=chunk["id"], confidence=0.62)
                    for ingredient in ingredient_ids:
                        graph.edge(ingredient, "TARGETS_OR_MODULATES", target, source="openFDA_text", evidence_ref=chunk["id"], confidence=0.55)

            if chunk["section"] == "indications_and_usage":
                for term in indication_terms(chunk["text"]):
                    ind = graph.node(f"indication:{slug(term)}", ["IndicationAndEffect"], name=term, profile_type="indication", source="openFDA_text", evidence_ref=chunk["id"], confidence=0.68)
                    effect = graph.node(f"effect:{slug(term)}", ["IndicationAndEffect"], name=f"Therapeutic effect on {term}", profile_type="therapeutic_effect", source="derived", evidence_ref=chunk["id"], confidence=0.64)
                    graph.edge(drug_node, "INDICATED_FOR", ind, source="openFDA_text", evidence_ref=chunk["id"], confidence=0.68)
                    graph.edge(drug_node, "HAS_THERAPEUTIC_EFFECT", effect, source="derived", evidence_ref=chunk["id"], confidence=0.64)
                    graph.edge(effect, "AFFECTS_CONDITION", ind, source="derived", evidence_ref=chunk["id"], confidence=0.62)
                    graph.edge(ind, "SUPPORTED_BY_EVIDENCE", ev, source="openFDA", evidence_ref=chunk["id"], confidence=1.0)

            if chunk["section"] in {"adverse_reactions", "warnings", "boxed_warning"}:
                relation = "HAS_WARNING" if chunk["section"] in {"warnings", "boxed_warning"} else "MAY_CAUSE"
                for term in adverse_terms(chunk["text"]):
                    safety = graph.node(f"safety:{slug(term)}", ["SafetyProfile"], name=term, profile_type="adverse_or_warning", source="openFDA_text", evidence_ref=chunk["id"], confidence=0.66)
                    graph.edge(drug_node, relation, safety, source="openFDA_text", evidence_ref=chunk["id"], confidence=0.66)
                    graph.edge(safety, "SUPPORTED_BY_EVIDENCE", ev, source="openFDA", evidence_ref=chunk["id"], confidence=1.0)

            if chunk["section"] == "contraindications":
                con = graph.node(f"contraindication:{slug(generic)}", ["SafetyProfile"], name=f"{generic} contraindication profile", profile_type="contraindication", summary=compact_text(chunk["text"], 700), source="openFDA", evidence_ref=chunk["id"], confidence=0.74)
                graph.edge(drug_node, "HAS_CONTRAINDICATION", con, source="openFDA", evidence_ref=chunk["id"], confidence=0.74)
                graph.edge(con, "SUPPORTED_BY_EVIDENCE", ev, source="openFDA", evidence_ref=chunk["id"], confidence=1.0)

            if chunk["section"] == "drug_interactions":
                inter = graph.node(f"interaction:{slug(generic)}", ["SafetyProfile"], name=f"{generic} interaction profile", profile_type="interaction", summary=compact_text(chunk["text"], 700), source="openFDA", evidence_ref=chunk["id"], confidence=0.72)
                graph.edge(drug_node, "HAS_INTERACTION", inter, source="openFDA", evidence_ref=chunk["id"], confidence=0.72)
                graph.edge(inter, "SUPPORTED_BY_EVIDENCE", ev, source="openFDA", evidence_ref=chunk["id"], confidence=1.0)

    stats = {
        "raw_drug_labels": raw_drug_count,
        "deduplicated_drug_products": len([n for n in graph.nodes.values() if "DrugProduct" in n["labels"]]),
    }
    return graph, stats


def collect_names(labels: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for label in labels:
        openfda = label.get("openfda", {})
        for value in [first_list(openfda.get("generic_name")), first_list(openfda.get("brand_name"))]:
            normalized = normalize_name(value)
            if normalized and normalized.lower() not in {x.lower() for x in names}:
                names.append(normalized)
        for ingredient in split_ingredients(first_list(openfda.get("generic_name"))):
            if ingredient and ingredient.lower() not in {x.lower() for x in names}:
                names.append(ingredient)
    return names


def collect_pubchem_names(labels: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for label in labels:
        for ingredient in split_ingredients(first_list(label.get("openfda", {}).get("generic_name"))):
            if ingredient and ingredient.lower() not in {x.lower() for x in names}:
                names.append(ingredient)
    return names


def write_csvs(graph: Graph) -> None:
    graph_dir = ROOT / "03_graph"
    with (graph_dir / "nodes.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "labels", "name", "properties_json"])
        writer.writeheader()
        for node in graph.nodes.values():
            props = node["properties"]
            writer.writerow({
                "id": node["id"],
                "labels": ";".join(node["labels"]),
                "name": props.get("name", ""),
                "properties_json": json.dumps(props, ensure_ascii=False, separators=(",", ":")),
            })
    with (graph_dir / "edges.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["source", "relation", "target", "properties_json"])
        writer.writeheader()
        for edge in graph.edges.values():
            writer.writerow({
                "source": edge["source"],
                "relation": edge["relation"],
                "target": edge["target"],
                "properties_json": json.dumps(edge["properties"], ensure_ascii=False, separators=(",", ":")),
            })


def cypher_files() -> None:
    import_cypher = """// Drug chemical action ontology V2 import
// Copy nodes.csv and edges.csv into Neo4j import directory before running.
CREATE CONSTRAINT drug_v2_ontology_node_id IF NOT EXISTS FOR (n:OntologyNode) REQUIRE n.id IS UNIQUE;

LOAD CSV WITH HEADERS FROM 'file:///nodes.csv' AS row
MERGE (n:OntologyNode {id: row.id})
SET n.labels_csv = row.labels,
    n.name = row.name,
    n.properties_json = row.properties_json,
    n.pack_id = 'drug_chemical_action_ontology_v2_20260517';

LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row
MATCH (s:OntologyNode {id: row.source})
MATCH (t:OntologyNode {id: row.target})
MERGE (s)-[r:ONTOLOGY_RELATION {type: row.relation, target_id: row.target}]->(t)
SET r.properties_json = row.properties_json,
    r.pack_id = 'drug_chemical_action_ontology_v2_20260517';
"""
    verify_cypher = """// Drug chemical action ontology V2 verification
MATCH (n:OntologyNode {pack_id:'drug_chemical_action_ontology_v2_20260517'})
RETURN count(n) AS nodes;

MATCH (:OntologyNode {pack_id:'drug_chemical_action_ontology_v2_20260517'})-[r:ONTOLOGY_RELATION {pack_id:'drug_chemical_action_ontology_v2_20260517'}]->()
RETURN count(r) AS edges;

MATCH (d:OntologyNode {pack_id:'drug_chemical_action_ontology_v2_20260517'})-[r:ONTOLOGY_RELATION]->(x)
WHERE d.labels_csv CONTAINS 'DrugProduct'
RETURN d.name AS drug, r.type AS relation, x.name AS target
LIMIT 50;
"""
    write_text(ROOT / "03_graph" / "import_drug_chemical_action_graph.cypher", import_cypher)
    write_text(ROOT / "03_graph" / "verify_drug_chemical_action_graph.cypher", verify_cypher)


def opencrab_node_type(labels: list[str]) -> str:
    if "OntologyClass" in labels:
        return "Class"
    if "EvidenceChunk" in labels:
        return "Topic"
    return "Entity"


def opencrab_entity_type(labels: list[str]) -> str:
    if any(label in labels for label in ["DrugProduct", "ActiveIngredient", "ChemicalProfile"]):
        return "product"
    if "Manufacturer" in labels:
        return "organization"
    return "other"


def promotion_package(graph: Graph) -> dict[str, Any]:
    nodes = []
    for node in graph.nodes.values():
        labels = node["labels"]
        node_type = opencrab_node_type(labels)
        props = dict(node["properties"])
        props["labels"] = labels
        if node_type == "Entity":
            props["entity_type"] = opencrab_entity_type(labels)
        nodes.append({"space": "concept", "node_type": node_type, "node_id": node["id"], "properties": props})
    edges = [
        {
            "from_space": "concept",
            "from_id": edge["source"],
            "relation": edge["relation"],
            "to_space": "concept",
            "to_id": edge["target"],
            "properties": edge["properties"],
        }
        for edge in graph.edges.values()
    ]
    return {
        "package_id": PACK_ID,
        "mission_id": "drug_chemical_action_v2",
        "run_id": f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
        "nodes": nodes,
        "edges": edges,
        "evidence_refs": [
            "01_raw/openfda_drug_labels.json",
            "01_raw/rxnorm_lookup.json",
            "01_raw/pubchem_properties.json",
        ],
        "claim_refs": [],
    }


def run_opencrab_dry_run(package_path: Path) -> dict[str, Any]:
    try:
        from crabharness.apply import apply_promotion_package  # type: ignore

        result = apply_promotion_package(package_path, dry_run=True)
        errors = result.get("errors", [])
        return {
            "created_at": NOW,
            "dry_run": True,
            "valid_nodes": len(result.get("node_receipts", [])),
            "errors": errors,
            "error_count": len(errors),
            "passed": len(errors) == 0,
        }
    except Exception as exc:
        return {
            "created_at": NOW,
            "dry_run": True,
            "valid_nodes": 0,
            "passed": False,
            "error_count": 1,
            "errors": [repr(exc)],
        }


def write_pack_files(graph: Graph, labels: list[dict[str, Any]], rxnorm: dict[str, Any], pubchem: dict[str, Any], build_stats: dict[str, Any], dry_run: dict[str, Any]) -> dict[str, Any]:
    nodes = list(graph.nodes.values())
    edges = list(graph.edges.values())
    relation_counts = Counter(edge["relation"] for edge in edges)
    label_counts = Counter(label for node in nodes for label in node["labels"])
    evidence_count = label_counts.get("EvidenceChunk", 0)
    rx_matches = len(rxnorm)
    pubchem_matches = len(pubchem)
    unique_lookup_names = len(collect_names(labels))
    unique_pubchem_names = len(collect_pubchem_names(labels))
    summary = {
        "pack_id": PACK_ID,
        "created_at": NOW,
        "nodes": len(nodes),
        "edges": len(edges),
        "node_min_pass": len(nodes) >= MIN_NODES,
        "node_max_pass": len(nodes) <= MAX_NODES,
        "edge_max_pass": len(edges) < MAX_EDGES,
        "opencrab_dry_run_pass": dry_run.get("passed", False),
        "openfda_labels_collected": len(labels),
        "raw_drug_labels": build_stats["raw_drug_labels"],
        "deduplicated_drug_products": build_stats["deduplicated_drug_products"],
        "rxnorm_lookup_names": unique_lookup_names,
        "rxnorm_matches": rx_matches,
        "rxnorm_match_rate": round(rx_matches / unique_lookup_names, 4) if unique_lookup_names else 0,
        "pubchem_lookup_names": unique_pubchem_names,
        "pubchem_matches": pubchem_matches,
        "pubchem_match_rate": round(pubchem_matches / unique_pubchem_names, 4) if unique_pubchem_names else 0,
        "evidence_chunks": evidence_count,
        "neo4j_executed": False,
        "relation_counts": dict(relation_counts),
        "label_counts": dict(label_counts),
    }
    summary["passed"] = all([
        summary["node_min_pass"],
        summary["node_max_pass"],
        summary["edge_max_pass"],
        summary["opencrab_dry_run_pass"],
    ])

    write_json(ROOT / "data" / "nodes.json", nodes)
    write_json(ROOT / "data" / "edges.json", edges)
    write_json(ROOT / "03_graph" / "nodes.json", nodes)
    write_json(ROOT / "03_graph" / "edges.json", edges)
    write_json(ROOT / "ontology" / "classes.json", sorted(label_counts))
    write_json(ROOT / "ontology" / "relations.json", sorted(relation_counts))
    write_json(ROOT / "ontology" / "relation_counts.json", dict(relation_counts))
    write_json(ROOT / "schema" / "drug_chemical_action_v2.schema.json", {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Drug Chemical Action Ontology V2 Node",
        "type": "object",
        "required": ["id", "labels", "properties"],
        "properties": {
            "id": {"type": "string"},
            "labels": {"type": "array", "items": {"type": "string"}},
            "properties": {"type": "object"},
        },
    })
    write_text(ROOT / "00_sources" / "sources.md", """# Sources

- openFDA Drug Label API: https://open.fda.gov/apis/drug/label/how-to-use-the-endpoint/
- PubChem PUG REST: https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest
- RxNorm/RxNav API: https://lhncbc.nlm.nih.gov/RxNav/APIs/RxNormAPIs.html

Only official/public stable sources were used. This pack excludes DrugBank, commercial databases, and unofficial scraping targets.
""")
    write_text(ROOT / "mapping" / "source_mapping.md", """# Source Mapping

- openFDA labels provide DrugProduct, dosage, manufacturer, label evidence chunks, pharmacologic classes, indications, mechanisms, warnings, adverse reactions, contraindications, and interactions.
- RxNorm/RxNav normalizes generic, brand, and ingredient names to RXCUI where matched.
- PubChem provides chemical profiles for normalized active ingredient names.
- Evidence chunks are section-level label excerpts linked through SUPPORTED_BY_EVIDENCE.
""")
    write_text(ROOT / "quality" / "medical_safety_note.md", f"""# Medical Safety Note

{MEDICAL_SAFETY_NOTE}

Clinical deployment requires review by qualified medical/pharmacy professionals, source-version governance, and regulatory validation.
""")
    write_text(ROOT / "pack.yaml", f"""id: {PACK_ID}
name: Drug Chemical Action Ontology V2
version: 0.2.0
domain: drug_chemistry_pharmacology
description: Official-source drug ontology covering products, active ingredients, chemical profiles, RxNorm normalization, mechanisms, targets/processes, indications/effects, and safety profiles.
node_minimum: {MIN_NODES}
node_maximum: {MAX_NODES}
edge_maximum: {MAX_EDGES}
neo4j: cypher_generated_not_executed
opencrab: promotion_package_dry_run_required
sources:
  - openFDA Drug Label API
  - PubChem PUG REST
  - RxNorm/RxNav API
""")
    write_text(ROOT / "README.md", f"""# Drug Chemical Action Ontology V2

OpenCrab-ingestable ontology pack for drug products, active ingredients, chemical profiles, RxNorm normalization, mechanisms of action, target/process concepts, indications/effects, and safety profiles.

## Counts

- Nodes: {summary['nodes']}
- Edges: {summary['edges']}
- Evidence chunks: {summary['evidence_chunks']}
- openFDA labels collected: {summary['openfda_labels_collected']}
- RxNorm matches: {summary['rxnorm_matches']} / {summary['rxnorm_lookup_names']}
- PubChem matches: {summary['pubchem_matches']} / {summary['pubchem_lookup_names']}
- OpenCrab dry-run: {'PASS' if summary['opencrab_dry_run_pass'] else 'FAIL'}

## Included

- `01_raw/`: source API payloads
- `02_normalized/`: normalized lookup summaries
- `data/`: canonical graph JSON
- `03_graph/`: JSON, CSV, Neo4j import/verify Cypher
- `opencrab/`: PromotionPackage and dry-run report
- `04_reports/`: validation and build summaries

## Safety

{MEDICAL_SAFETY_NOTE}
""")
    write_json(ROOT / "04_reports" / "build_summary.json", summary)
    write_text(ROOT / "04_reports" / "validation_report.md", f"""# Validation Report

- Pack: `{PACK_ID}`
- Nodes: {summary['nodes']}
- Edges: {summary['edges']}
- Node requirement >= {MIN_NODES}: {'PASS' if summary['node_min_pass'] else 'FAIL'}
- Node requirement <= {MAX_NODES}: {'PASS' if summary['node_max_pass'] else 'FAIL'}
- Edge requirement < {MAX_EDGES}: {'PASS' if summary['edge_max_pass'] else 'FAIL'}
- OpenCrab dry-run: {'PASS' if summary['opencrab_dry_run_pass'] else 'FAIL'}
- Neo4j execution: skipped; import/verify Cypher generated.
- openFDA labels collected: {summary['openfda_labels_collected']}
- Deduplicated drug products: {summary['deduplicated_drug_products']}
- Evidence chunks: {summary['evidence_chunks']}
- RxNorm match rate: {summary['rxnorm_match_rate']}
- PubChem match rate: {summary['pubchem_match_rate']}

## Safety

{MEDICAL_SAFETY_NOTE}
""")
    write_text(ROOT / "examples" / "sample_query.md", """# Sample Query Scenarios

1. Given a drug, list active ingredients.
2. Given an ingredient, show PubChem chemical profile.
3. Given a drug, show RxNorm RXCUI normalization.
4. Given a drug, list mechanism, therapeutic effects, adverse effects, warnings, contraindications, and interactions.
5. Given a safety profile node, list drugs connected through MAY_CAUSE or HAS_WARNING.
""")
    return summary


def zip_root() -> Path:
    zip_dir = ROOT / "05_zip"
    zip_dir.mkdir(parents=True, exist_ok=True)
    zip_path = zip_dir / f"{PACK_ID}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in ROOT.rglob("*"):
            if path.is_dir() or path == zip_path:
                continue
            zf.write(path, path.relative_to(ROOT))
    return zip_path


def final_zip_validation(zip_path: Path) -> dict[str, Any]:
    required = [
        "pack.yaml",
        "README.md",
        "schema/drug_chemical_action_v2.schema.json",
        "ontology/classes.json",
        "ontology/relations.json",
        "data/nodes.json",
        "data/edges.json",
        "03_graph/import_drug_chemical_action_graph.cypher",
        "03_graph/verify_drug_chemical_action_graph.cypher",
        "opencrab/promotion_package.json",
        "opencrab/dry_run_report.json",
        "04_reports/validation_report.md",
    ]
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
    return {
        "zip_path": str(zip_path),
        "zip_bytes": zip_path.stat().st_size,
        "required_files": {name: name in names for name in required},
        "required_files_pass": all(name in names for name in required),
    }


def main() -> None:
    for sub in [
        "00_sources", "01_raw", "02_normalized", "03_graph", "04_reports", "05_zip",
        "ontology", "schema", "mapping", "opencrab", "data", "quality", "examples",
    ]:
        (ROOT / sub).mkdir(parents=True, exist_ok=True)

    openfda_cache = ROOT / "01_raw" / "openfda_drug_labels.json"
    rxnorm_cache = ROOT / "01_raw" / "rxnorm_lookup.json"
    pubchem_cache = ROOT / "01_raw" / "pubchem_properties.json"

    if openfda_cache.exists():
        labels = json.loads(openfda_cache.read_text(encoding="utf-8"))
    else:
        labels = fetch_openfda_labels()
        write_json(openfda_cache, labels)

    lookup_names = collect_names(labels)[:RXNORM_LOOKUP_LIMIT]
    if rxnorm_cache.exists():
        rxnorm = json.loads(rxnorm_cache.read_text(encoding="utf-8"))
    else:
        rxnorm: dict[str, Any] = {}
        for name in lookup_names:
            result = fetch_rxnorm(name)
            if result:
                rxnorm[name.lower()] = result
            time.sleep(0.08)
        write_json(rxnorm_cache, rxnorm)
    write_json(ROOT / "02_normalized" / "rxnorm_lookup_names.json", lookup_names)

    pubchem_names = collect_pubchem_names(labels)[:PUBCHEM_LOOKUP_LIMIT]
    if pubchem_cache.exists():
        pubchem = json.loads(pubchem_cache.read_text(encoding="utf-8"))
    else:
        pubchem: dict[str, Any] = {}
        for name in pubchem_names:
            result = fetch_pubchem(name)
            if result:
                pubchem[name.lower()] = result
            time.sleep(0.05)
        write_json(pubchem_cache, pubchem)
    write_json(ROOT / "02_normalized" / "pubchem_lookup_names.json", pubchem_names)

    graph, build_stats = build_graph(labels, rxnorm, pubchem)
    write_csvs(graph)
    cypher_files()
    promotion = promotion_package(graph)
    promotion_path = ROOT / "opencrab" / "promotion_package.json"
    write_json(promotion_path, promotion)
    dry_run = run_opencrab_dry_run(promotion_path)
    write_json(ROOT / "opencrab" / "dry_run_report.json", dry_run)
    summary = write_pack_files(graph, labels, rxnorm, pubchem, build_stats, dry_run)
    zip_path = zip_root()
    zip_validation = final_zip_validation(zip_path)
    summary.update(zip_validation)
    summary["passed"] = bool(summary["passed"] and zip_validation["required_files_pass"])
    write_json(ROOT / "04_reports" / "build_summary.json", summary)
    zip_path = zip_root()
    summary.update(final_zip_validation(zip_path))
    summary["passed"] = bool(summary["passed"] and summary["required_files_pass"])
    write_json(ROOT / "04_reports" / "build_summary.json", summary)
    zip_root()
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
