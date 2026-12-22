package com.taxonomy.api.repository;

import com.taxonomy.api.entity.Concept;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

@Repository
public interface ConceptRepository extends JpaRepository<Concept, UUID> {

    /** Terms belong to every version of their collection, a class that a build has added only to those with an edge to it. */
    String OF_VERSION = """
         FROM Concept c JOIN TaxonomyVersion v ON v.collection = c.collection
        WHERE v.id = :versionId
          AND (EXISTS (SELECT 1 FROM ConceptOccurrence o WHERE o.concept = c)
               OR EXISTS (SELECT 1 FROM TaxonomyEdge e
                          WHERE e.taxonomyVersion = v AND (e.parentConcept = c OR e.childConcept = c)))
        """;

    @Query("SELECT c" + OF_VERSION)
    List<Concept> findByVersion(@Param("versionId") UUID versionId);

    @Query("SELECT COUNT(c)" + OF_VERSION)
    long countByVersion(@Param("versionId") UUID versionId);

    Optional<Concept> findByCollectionIdAndCanonical(UUID collectionId, String canonical);

    @Query("SELECT c" + OF_VERSION + " AND LOWER(c.canonical) LIKE LOWER(CONCAT('%', :query, '%')) ORDER BY c.score DESC")
    Page<Concept> searchByVersion(@Param("versionId") UUID versionId, @Param("query") String query, Pageable pageable);
}
