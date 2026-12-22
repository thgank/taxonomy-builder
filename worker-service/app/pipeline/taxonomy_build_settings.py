from __future__ import annotations

from dataclasses import dataclass

from app.config import config


@dataclass(frozen=True)
class BuildSettings:
    method: str
    max_depth: int
    sim_threshold: float
    parent_pool_size: int
    max_children_per_parent: int
    adaptive_percentile: int
    quality_thresholds: dict[str, float]
    enforce_quality_gate: bool
    orphan_linking_enabled: bool
    orphan_link_threshold: float
    orphan_link_max_links: int
    component_bridging_enabled: bool
    component_bridge_threshold: float
    component_bridge_max_links: int
    bridge_max_new_children_per_parent: int
    bridge_parent_load_penalty_alpha: float
    min_parent_doc_freq: int
    adaptive_edge_accept_percentile: float
    target_largest_component_ratio: float
    anchor_bridging_enabled: bool
    connectivity_repair_enabled: bool
    lcr_recovery_mode_enabled: bool
    lcr_recovery_margin: float
    adaptive_target_lcr_enabled: bool
    adaptive_target_lcr_value: float
    adaptive_target_lcr_min_coverage: float
    adaptive_target_lcr_min_components: int
    adaptive_target_lcr_gap_trigger: float
    adaptive_target_component_ratio: float
    adaptive_target_component_min_count: int
    coverage_recovery_enabled: bool
    coverage_recovery_target: float
    hubness_protected_max_per_parent: int
    orientation_sanity_enabled: bool
    orientation_sanity_low_score_threshold: float
    orientation_sanity_max_rewrites: int
    root_consolidation_enabled: bool
    root_consolidation_min_similarity: float
    root_consolidation_max_root_outdegree: int
    root_consolidation_max_links: int
    hearst_trigger_fallback_enabled: bool
    hearst_trigger_fallback_max_pairs: int
    anchor_bridge_max_links: int
    connectivity_repair_max_links: int
    coverage_recovery_max_links: int
    hearst_soft_mode: bool
    adaptive_thresholds_enabled: bool
    threshold_profile_name: str
    edge_ranker_enabled: bool
    edge_ranker_model_path: str
    edge_ranker_blend_alpha: float
    edge_ranker_min_confidence: float
    enable_hypernym_ranker: bool
    hypernym_ranker_model_path: str
    hypernym_ranker_min_score: float
    hypernym_ranker_top_k: int
    hypernym_ranker_require_family_compatibility: bool
    evidence_linking_enabled: bool
    evidence_top_k: int
    evidence_max_pairs_per_job: int
    llm_edge_judge_enabled: bool
    llm_max_candidates_per_job: int
    llm_min_risk_score: float
    llm_near_threshold_margin: float
    llm_prompt_evidence_top_k: int
    llm_score_blend_alpha: float
    llm_accept_confidence: float
    llm_reverse_confidence: float
    llm_reject_confidence: float
    repair_edge_llm_gate_enabled: bool
    repair_edge_require_llm_accept: bool
    repair_edge_min_score_without_llm: float
    repair_edge_min_semantic_without_llm: float
    repair_edge_min_score_with_soft_llm_reject: float
    repair_edge_min_semantic_with_soft_llm_reject: float
    repair_edge_strong_reject_confidence: float
    repair_edge_strong_reject_categories: tuple[str, ...]
    repair_edge_low_trust_methods: tuple[str, ...]
    active_learning_enabled: bool
    active_learning_batch_size: int
    active_learning_min_risk_score: float
    per_lang_min_coverage: float
    cross_lang_consistency_min: float
    global_selector_enabled: bool
    selector_include_rejected_candidates: bool
    selector_score_floor: float
    selector_min_bridge_score: float
    selector_parent_cap: int
    selector_connectivity_bonus: float
    selector_orphan_bonus: float
    selector_max_edges_factor: float
    enable_stage_c_global_optimizer: bool
    stage_c_objective_enabled: bool
    stage_c_specific_parent_promotion_enabled: bool
    stage_c_repair_budget: int
    stage_c_llm_repair_budget: int
    stage_c_generic_edge_ratio_target: float
    stage_c_low_trust_ratio_target: float
    stage_c_beam_width: int
    stage_c_max_candidate_pool: int
    stage_c_min_edge_score: float
    stage_c_min_ranker_score: float
    stage_c_llm_cluster_planner_enabled: bool
    stage_c_llm_planner_max_units: int
    stage_c_llm_planner_timeout_seconds: float
    stage_c_llm_planner_terms_per_request: int
    stage_c_llm_planner_components_per_request: int
    stage_c_llm_planner_existing_edges_per_request: int
    stage_c_llm_planner_max_batches: int
    stage_c_llm_validate_planned_edges_enabled: bool
    stage_c_llm_validate_min_confidence: float
    synthetic_parent_induction_enabled: bool
    synthetic_parent_min_children: int
    synthetic_parent_max_parents: int
    synthetic_parent_max_children_per_parent: int
    synthetic_parent_min_child_score: float
    synthetic_parent_docfreq_score_floor: float
    synthetic_parent_docfreq_min_child_df: int
    synthetic_parent_global_root_enabled: bool
    synthetic_parent_global_root_label: str
    synthetic_parent_attach_existing_roots: bool
    synthetic_parent_max_existing_roots: int


def load_build_settings(params: dict, concept_count: int) -> BuildSettings:
    quality_thresholds = {
        "min_edge_density": float(
            params.get("quality_min_edge_density", config.quality_min_edge_density)
        ),
        "min_largest_component_ratio": float(
            params.get(
                "quality_min_largest_component_ratio",
                config.quality_min_largest_component_ratio,
            )
        ),
        "max_hubness": float(params.get("quality_max_hubness", config.quality_max_hubness)),
        "max_lexical_noise_rate": float(
            params.get("quality_max_lexical_noise_rate", config.quality_max_lexical_noise_rate)
        ),
    }
    return BuildSettings(
        method=params.get("method_taxonomy", "hybrid"),
        max_depth=int(params.get("max_depth", config.max_depth)),
        sim_threshold=float(params.get("similarity_threshold", config.similarity_threshold)),
        parent_pool_size=int(params.get("parent_pool_size", config.parent_pool_size)),
        max_children_per_parent=int(
            params.get("max_children_per_parent", config.max_children_per_parent)
        ),
        adaptive_percentile=int(params.get("adaptive_percentile", config.adaptive_percentile)),
        quality_thresholds=quality_thresholds,
        enforce_quality_gate=bool(params.get("enforce_quality_gate", False)),
        orphan_linking_enabled=bool(
            params.get("orphan_linking_enabled", config.orphan_linking_enabled)
        ),
        orphan_link_threshold=float(
            params.get("orphan_link_threshold", config.orphan_link_threshold)
        ),
        orphan_link_max_links=int(
            params.get("orphan_link_max_links", config.orphan_link_max_links)
        ),
        component_bridging_enabled=bool(
            params.get("component_bridging_enabled", config.component_bridging_enabled)
        ),
        component_bridge_threshold=float(
            params.get("component_bridge_threshold", config.component_bridge_threshold)
        ),
        component_bridge_max_links=int(
            params.get("component_bridge_max_links", config.component_bridge_max_links)
        ),
        bridge_max_new_children_per_parent=int(
            params.get(
                "bridge_max_new_children_per_parent",
                config.bridge_max_new_children_per_parent,
            )
        ),
        bridge_parent_load_penalty_alpha=float(
            params.get(
                "bridge_parent_load_penalty_alpha",
                config.bridge_parent_load_penalty_alpha,
            )
        ),
        min_parent_doc_freq=int(params.get("min_parent_doc_freq", config.min_parent_doc_freq)),
        adaptive_edge_accept_percentile=float(params.get("adaptive_edge_accept_percentile", 25)),
        target_largest_component_ratio=float(
            params.get(
                "target_largest_component_ratio",
                quality_thresholds["min_largest_component_ratio"],
            )
        ),
        anchor_bridging_enabled=bool(
            params.get("anchor_bridging_enabled", config.anchor_bridging_enabled)
        ),
        connectivity_repair_enabled=bool(
            params.get("connectivity_repair_enabled", config.connectivity_repair_enabled)
        ),
        lcr_recovery_mode_enabled=bool(params.get("lcr_recovery_mode_enabled", True)),
        lcr_recovery_margin=float(params.get("lcr_recovery_margin", 0.02)),
        adaptive_target_lcr_enabled=bool(
            params.get("adaptive_target_lcr_enabled", config.adaptive_target_lcr_enabled)
        ),
        adaptive_target_lcr_value=float(
            params.get("adaptive_target_lcr_value", config.adaptive_target_lcr_value)
        ),
        adaptive_target_lcr_min_coverage=float(
            params.get(
                "adaptive_target_lcr_min_coverage",
                config.adaptive_target_lcr_min_coverage,
            )
        ),
        adaptive_target_lcr_min_components=int(
            params.get(
                "adaptive_target_lcr_min_components",
                config.adaptive_target_lcr_min_components,
            )
        ),
        adaptive_target_lcr_gap_trigger=float(
            params.get(
                "adaptive_target_lcr_gap_trigger",
                config.adaptive_target_lcr_gap_trigger,
            )
        ),
        adaptive_target_component_ratio=float(
            params.get(
                "adaptive_target_component_ratio",
                config.adaptive_target_component_ratio,
            )
        ),
        adaptive_target_component_min_count=int(
            params.get(
                "adaptive_target_component_min_count",
                config.adaptive_target_component_min_count,
            )
        ),
        coverage_recovery_enabled=bool(
            params.get("coverage_recovery_enabled", config.coverage_recovery_enabled)
        ),
        coverage_recovery_target=float(params.get("coverage_recovery_target", 0.64)),
        hubness_protected_max_per_parent=int(
            params.get(
                "hubness_protected_max_per_parent",
                config.hubness_protected_max_per_parent,
            )
        ),
        orientation_sanity_enabled=bool(
            params.get("orientation_sanity_enabled", config.orientation_sanity_enabled)
        ),
        orientation_sanity_low_score_threshold=float(
            params.get(
                "orientation_sanity_low_score_threshold",
                config.orientation_sanity_low_score_threshold,
            )
        ),
        orientation_sanity_max_rewrites=int(
            params.get(
                "orientation_sanity_max_rewrites",
                config.orientation_sanity_max_rewrites,
            )
        ),
        root_consolidation_enabled=bool(
            params.get("root_consolidation_enabled", config.root_consolidation_enabled)
        ),
        root_consolidation_min_similarity=float(
            params.get(
                "root_consolidation_min_similarity",
                config.root_consolidation_min_similarity,
            )
        ),
        root_consolidation_max_root_outdegree=int(
            params.get(
                "root_consolidation_max_root_outdegree",
                config.root_consolidation_max_root_outdegree,
            )
        ),
        root_consolidation_max_links=int(
            params.get("root_consolidation_max_links", max(6, concept_count // 8))
        ),
        hearst_trigger_fallback_enabled=bool(
            params.get("hearst_trigger_fallback_enabled", config.hearst_trigger_fallback_enabled)
        ),
        hearst_trigger_fallback_max_pairs=int(
            params.get("hearst_trigger_fallback_max_pairs", max(5, concept_count // 8))
        ),
        anchor_bridge_max_links=int(
            params.get("anchor_bridge_max_links", max(12, concept_count // 3))
        ),
        connectivity_repair_max_links=int(
            params.get("connectivity_repair_max_links", max(10, concept_count // 4))
        ),
        coverage_recovery_max_links=int(
            params.get("coverage_recovery_max_links", max(8, concept_count // 5))
        ),
        hearst_soft_mode=bool(params.get("hearst_soft_mode", True)),
        adaptive_thresholds_enabled=bool(
            params.get("adaptive_thresholds_enabled", config.adaptive_thresholds_enabled)
        ),
        threshold_profile_name=str(
            params.get("threshold_profile_name", config.threshold_profile_name)
        ),
        edge_ranker_enabled=bool(
            params.get("edge_ranker_enabled", config.edge_ranker_enabled)
        ),
        edge_ranker_model_path=str(
            params.get("edge_ranker_model_path", config.edge_ranker_model_path)
        ),
        edge_ranker_blend_alpha=float(
            params.get("edge_ranker_blend_alpha", config.edge_ranker_blend_alpha)
        ),
        edge_ranker_min_confidence=float(
            params.get("edge_ranker_min_confidence", config.edge_ranker_min_confidence)
        ),
        enable_hypernym_ranker=bool(
            params.get("enable_hypernym_ranker", config.enable_hypernym_ranker)
        ),
        hypernym_ranker_model_path=str(
            params.get("hypernym_ranker_model_path", config.hypernym_ranker_model_path)
        ),
        hypernym_ranker_min_score=float(
            params.get("hypernym_ranker_min_score", config.hypernym_ranker_min_score)
        ),
        hypernym_ranker_top_k=int(
            params.get("hypernym_ranker_top_k", config.hypernym_ranker_top_k)
        ),
        hypernym_ranker_require_family_compatibility=bool(
            params.get(
                "hypernym_ranker_require_family_compatibility",
                config.hypernym_ranker_require_family_compatibility,
            )
        ),
        evidence_linking_enabled=bool(
            params.get("evidence_linking_enabled", config.evidence_linking_enabled)
        ),
        evidence_top_k=int(
            params.get("evidence_top_k", config.evidence_top_k)
        ),
        evidence_max_pairs_per_job=int(
            params.get("evidence_max_pairs_per_job", config.evidence_max_pairs_per_job)
        ),
        llm_edge_judge_enabled=bool(
            params.get("llm_edge_judge_enabled", config.llm_edge_judge_enabled)
        ),
        llm_max_candidates_per_job=int(
            params.get("llm_max_candidates_per_job", config.llm_max_candidates_per_job)
        ),
        llm_min_risk_score=float(
            params.get("llm_min_risk_score", config.llm_min_risk_score)
        ),
        llm_near_threshold_margin=float(
            params.get("llm_near_threshold_margin", config.llm_near_threshold_margin)
        ),
        llm_prompt_evidence_top_k=int(
            params.get("llm_prompt_evidence_top_k", config.llm_prompt_evidence_top_k)
        ),
        llm_score_blend_alpha=float(
            params.get("llm_score_blend_alpha", config.llm_score_blend_alpha)
        ),
        llm_accept_confidence=float(
            params.get("llm_accept_confidence", config.llm_accept_confidence)
        ),
        llm_reverse_confidence=float(
            params.get("llm_reverse_confidence", config.llm_reverse_confidence)
        ),
        llm_reject_confidence=float(
            params.get("llm_reject_confidence", config.llm_reject_confidence)
        ),
        repair_edge_llm_gate_enabled=bool(
            params.get("repair_edge_llm_gate_enabled", config.repair_edge_llm_gate_enabled)
        ),
        repair_edge_require_llm_accept=bool(
            params.get("repair_edge_require_llm_accept", config.repair_edge_require_llm_accept)
        ),
        repair_edge_min_score_without_llm=float(
            params.get("repair_edge_min_score_without_llm", config.repair_edge_min_score_without_llm)
        ),
        repair_edge_min_semantic_without_llm=float(
            params.get(
                "repair_edge_min_semantic_without_llm",
                config.repair_edge_min_semantic_without_llm,
            )
        ),
        repair_edge_min_score_with_soft_llm_reject=float(
            params.get(
                "repair_edge_min_score_with_soft_llm_reject",
                config.repair_edge_min_score_with_soft_llm_reject,
            )
        ),
        repair_edge_min_semantic_with_soft_llm_reject=float(
            params.get(
                "repair_edge_min_semantic_with_soft_llm_reject",
                config.repair_edge_min_semantic_with_soft_llm_reject,
            )
        ),
        repair_edge_strong_reject_confidence=float(
            params.get(
                "repair_edge_strong_reject_confidence",
                config.repair_edge_strong_reject_confidence,
            )
        ),
        repair_edge_strong_reject_categories=tuple(
            category
            for category in (
                str(
                    params.get(
                        "repair_edge_strong_reject_categories",
                        ",".join(config.repair_edge_strong_reject_categories),
                    )
                )
                .lower()
                .replace(" ", "")
                .split(",")
            )
            if category
        ),
        repair_edge_low_trust_methods=tuple(
            method
            for method in (
                str(
                    params.get(
                        "repair_edge_low_trust_methods",
                        ",".join(config.repair_edge_low_trust_methods),
                    )
                )
                .lower()
                .replace(" ", "")
                .split(",")
            )
            if method
        ),
        active_learning_enabled=bool(
            params.get("active_learning_enabled", config.active_learning_enabled)
        ),
        active_learning_batch_size=int(
            params.get("active_learning_batch_size", config.active_learning_batch_size)
        ),
        active_learning_min_risk_score=float(
            params.get("active_learning_min_risk_score", config.active_learning_min_risk_score)
        ),
        per_lang_min_coverage=float(
            params.get("per_lang_min_coverage", config.per_lang_min_coverage)
        ),
        cross_lang_consistency_min=float(
            params.get("cross_lang_consistency_min", config.cross_lang_consistency_min)
        ),
        global_selector_enabled=bool(
            params.get("global_selector_enabled", config.global_selector_enabled)
        ),
        selector_include_rejected_candidates=bool(
            params.get(
                "selector_include_rejected_candidates",
                config.selector_include_rejected_candidates,
            )
        ),
        selector_score_floor=float(
            params.get("selector_score_floor", config.selector_score_floor)
        ),
        selector_min_bridge_score=float(
            params.get("selector_min_bridge_score", config.selector_min_bridge_score)
        ),
        selector_parent_cap=int(
            params.get("selector_parent_cap", config.selector_parent_cap)
        ),
        selector_connectivity_bonus=float(
            params.get("selector_connectivity_bonus", config.selector_connectivity_bonus)
        ),
        selector_orphan_bonus=float(
            params.get("selector_orphan_bonus", config.selector_orphan_bonus)
        ),
        selector_max_edges_factor=float(
            params.get("selector_max_edges_factor", config.selector_max_edges_factor)
        ),
        enable_stage_c_global_optimizer=bool(
            params.get("enable_stage_c_global_optimizer", config.enable_stage_c_global_optimizer)
        ),
        stage_c_objective_enabled=bool(
            params.get("stage_c_objective_enabled", config.stage_c_objective_enabled)
        ),
        stage_c_specific_parent_promotion_enabled=bool(
            params.get(
                "stage_c_specific_parent_promotion_enabled",
                config.stage_c_specific_parent_promotion_enabled,
            )
        ),
        stage_c_repair_budget=int(
            params.get("stage_c_repair_budget", config.stage_c_repair_budget)
        ),
        stage_c_llm_repair_budget=int(
            params.get("stage_c_llm_repair_budget", config.stage_c_llm_repair_budget)
        ),
        stage_c_generic_edge_ratio_target=float(
            params.get(
                "stage_c_generic_edge_ratio_target",
                config.stage_c_generic_edge_ratio_target,
            )
        ),
        stage_c_low_trust_ratio_target=float(
            params.get("stage_c_low_trust_ratio_target", config.stage_c_low_trust_ratio_target)
        ),
        stage_c_beam_width=int(
            params.get("stage_c_beam_width", config.stage_c_beam_width)
        ),
        stage_c_max_candidate_pool=int(
            params.get("stage_c_max_candidate_pool", config.stage_c_max_candidate_pool)
        ),
        stage_c_min_edge_score=float(
            params.get("stage_c_min_edge_score", config.stage_c_min_edge_score)
        ),
        stage_c_min_ranker_score=float(
            params.get("stage_c_min_ranker_score", config.stage_c_min_ranker_score)
        ),
        stage_c_llm_cluster_planner_enabled=bool(
            params.get(
                "stage_c_llm_cluster_planner_enabled",
                config.stage_c_llm_cluster_planner_enabled,
            )
        ),
        stage_c_llm_planner_max_units=int(
            params.get("stage_c_llm_planner_max_units", config.stage_c_llm_planner_max_units)
        ),
        stage_c_llm_planner_timeout_seconds=float(
            params.get(
                "stage_c_llm_planner_timeout_seconds",
                config.stage_c_llm_planner_timeout_seconds,
            )
        ),
        stage_c_llm_planner_terms_per_request=int(
            params.get(
                "stage_c_llm_planner_terms_per_request",
                config.stage_c_llm_planner_terms_per_request,
            )
        ),
        stage_c_llm_planner_components_per_request=int(
            params.get(
                "stage_c_llm_planner_components_per_request",
                config.stage_c_llm_planner_components_per_request,
            )
        ),
        stage_c_llm_planner_existing_edges_per_request=int(
            params.get(
                "stage_c_llm_planner_existing_edges_per_request",
                config.stage_c_llm_planner_existing_edges_per_request,
            )
        ),
        stage_c_llm_planner_max_batches=int(
            params.get(
                "stage_c_llm_planner_max_batches",
                config.stage_c_llm_planner_max_batches,
            )
        ),
        stage_c_llm_validate_planned_edges_enabled=bool(
            params.get(
                "stage_c_llm_validate_planned_edges_enabled",
                config.stage_c_llm_validate_planned_edges_enabled,
            )
        ),
        stage_c_llm_validate_min_confidence=float(
            params.get(
                "stage_c_llm_validate_min_confidence",
                config.stage_c_llm_validate_min_confidence,
            )
        ),
        synthetic_parent_induction_enabled=bool(
            params.get(
                "synthetic_parent_induction_enabled",
                config.synthetic_parent_induction_enabled,
            )
        ),
        synthetic_parent_min_children=int(
            params.get(
                "synthetic_parent_min_children",
                config.synthetic_parent_min_children,
            )
        ),
        synthetic_parent_max_parents=int(
            params.get(
                "synthetic_parent_max_parents",
                config.synthetic_parent_max_parents,
            )
        ),
        synthetic_parent_max_children_per_parent=int(
            params.get(
                "synthetic_parent_max_children_per_parent",
                config.synthetic_parent_max_children_per_parent,
            )
        ),
        synthetic_parent_min_child_score=float(
            params.get(
                "synthetic_parent_min_child_score",
                config.synthetic_parent_min_child_score,
            )
        ),
        synthetic_parent_docfreq_score_floor=float(
            params.get(
                "synthetic_parent_docfreq_score_floor",
                config.synthetic_parent_docfreq_score_floor,
            )
        ),
        synthetic_parent_docfreq_min_child_df=int(
            params.get(
                "synthetic_parent_docfreq_min_child_df",
                config.synthetic_parent_docfreq_min_child_df,
            )
        ),
        synthetic_parent_global_root_enabled=bool(
            params.get(
                "synthetic_parent_global_root_enabled",
                config.synthetic_parent_global_root_enabled,
            )
        ),
        synthetic_parent_global_root_label=str(
            params.get(
                "synthetic_parent_global_root_label",
                config.synthetic_parent_global_root_label,
            )
        ),
        synthetic_parent_attach_existing_roots=bool(
            params.get(
                "synthetic_parent_attach_existing_roots",
                config.synthetic_parent_attach_existing_roots,
            )
        ),
        synthetic_parent_max_existing_roots=int(
            params.get(
                "synthetic_parent_max_existing_roots",
                config.synthetic_parent_max_existing_roots,
            )
        ),
    )
