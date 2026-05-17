// Drug chemical action ontology V2 import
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
