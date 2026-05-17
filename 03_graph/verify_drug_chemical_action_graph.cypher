// Drug chemical action ontology V2 verification
MATCH (n:OntologyNode {pack_id:'drug_chemical_action_ontology_v2_20260517'})
RETURN count(n) AS nodes;

MATCH (:OntologyNode {pack_id:'drug_chemical_action_ontology_v2_20260517'})-[r:ONTOLOGY_RELATION {pack_id:'drug_chemical_action_ontology_v2_20260517'}]->()
RETURN count(r) AS edges;

MATCH (d:OntologyNode {pack_id:'drug_chemical_action_ontology_v2_20260517'})-[r:ONTOLOGY_RELATION]->(x)
WHERE d.labels_csv CONTAINS 'DrugProduct'
RETURN d.name AS drug, r.type AS relation, x.name AS target
LIMIT 50;
