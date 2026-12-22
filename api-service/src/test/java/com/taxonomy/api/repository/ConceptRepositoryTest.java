package com.taxonomy.api.repository;

import com.taxonomy.api.entity.Concept;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.jdbc.AutoConfigureTestDatabase;
import org.springframework.boot.test.autoconfigure.orm.jpa.DataJpaTest;
import org.springframework.data.domain.PageRequest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.TestPropertySource;

import java.util.List;
import java.util.UUID;
import java.util.stream.Stream;

import static org.junit.jupiter.api.Assertions.assertEquals;

@DataJpaTest
@AutoConfigureTestDatabase(replace = AutoConfigureTestDatabase.Replace.NONE)
@ActiveProfiles("test")
@TestPropertySource(properties = "spring.datasource.url=jdbc:h2:mem:concepts;MODE=PostgreSQL;DATABASE_TO_LOWER=TRUE;"
        + "INIT=CREATE DOMAIN IF NOT EXISTS taxonomy_status AS VARCHAR(16)")
class ConceptRepositoryTest {

    private static final UUID COLLECTION = UUID.randomUUID();

    @Autowired
    private JdbcTemplate db;

    @Autowired
    private ConceptRepository conceptRepo;

    /** Two versions of one collection: the older one has added the class "creature", the newer one "animal". */
    private UUID version;

    @BeforeEach
    void setUp() {
        db.execute("SET REFERENTIAL_INTEGRITY FALSE"); // the documents do not matter here
        var cat = term("cat", 0.9);
        term("Catalan", 0.8);
        edge(version(COLLECTION), concept(COLLECTION, "creature", 0), cat);
        version = version(COLLECTION);
        edge(version, concept(COLLECTION, "animal", 0), cat);
        occurrence(concept(UUID.randomUUID(), "cathedral", 1)); // a term of another collection
    }

    @Test
    void versionHasTheTermsOfItsCollectionAndItsOwnClasses() {
        var labels = conceptRepo.findByVersion(version).stream().map(Concept::getCanonical).sorted().toList();

        assertEquals(List.of("Catalan", "animal", "cat"), labels);
        assertEquals(3, conceptRepo.countByVersion(version));
    }

    @Test
    void searchIgnoresCaseAndGoesByScore() {
        var found = conceptRepo.searchByVersion(version, "CAT", PageRequest.of(0, 1));

        assertEquals(List.of("cat"), found.map(Concept::getCanonical).getContent());
        assertEquals(2, found.getTotalElements());
        assertEquals(0, conceptRepo.searchByVersion(version, "creature", PageRequest.of(0, 10)).getTotalElements());
    }

    private UUID version(UUID collection) {
        return insert("taxonomy_versions (id, collection_id, algorithm, status) VALUES (?, ?, 'hybrid', 'READY')", collection);
    }

    private UUID term(String label, double score) {
        var concept = concept(COLLECTION, label, score);
        occurrence(concept);
        return concept;
    }

    private UUID concept(UUID collection, String label, double score) {
        return insert("concepts (id, collection_id, canonical, score) VALUES (?, ?, ?, ?)", collection, label, score);
    }

    private void occurrence(UUID concept) {
        insert("concept_occurrences (id, concept_id, chunk_id, confidence) VALUES (?, ?, ?, 1)", concept, UUID.randomUUID());
    }

    private void edge(UUID version, UUID parent, UUID child) {
        insert("taxonomy_edges (id, taxonomy_version_id, parent_concept_id, child_concept_id, relation, score) "
                + "VALUES (?, ?, ?, ?, 'is_a', 1)", version, parent, child);
    }

    private UUID insert(String row, Object... values) {
        var id = UUID.randomUUID();
        db.update("INSERT INTO " + row, Stream.concat(Stream.of(id), Stream.of(values)).toArray());
        return id;
    }
}
