from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class StageCCandidate:
    parent: str
    child: str
    score: float
    method: str
    edge: dict
    feature_vector: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)
    decisions: tuple[str, ...] = ()
    source_set: tuple[str, ...] = ()


@dataclass(frozen=True)
class StageCGraphState:
    edges: tuple[dict, ...]
    nodes: tuple[str, ...]
    coverage: float
    largest_component_ratio: float
    fragmentation_index: float
    generic_edge_ratio: float
    low_trust_repair_ratio: float
    hubness: float


@dataclass(frozen=True)
class StageCObjectiveBreakdown:
    objective_delta: float
    coverage_delta: float
    lcr_delta: float
    fragmentation_delta: float
    depth_bonus: float
    confidence_bonus: float
    generic_penalty: float
    repair_penalty: float
    hubness_penalty: float
    cycle_penalty: float
    selection_reason: str

    def as_feature_vector(self) -> dict[str, float | str]:
        return {
            "stage_c_objective_delta": round(self.objective_delta, 6),
            "stage_c_coverage_delta": round(self.coverage_delta, 6),
            "stage_c_lcr_delta": round(self.lcr_delta, 6),
            "stage_c_fragmentation_delta": round(self.fragmentation_delta, 6),
            "stage_c_depth_bonus": round(self.depth_bonus, 6),
            "stage_c_confidence_bonus": round(self.confidence_bonus, 6),
            "stage_c_generic_penalty": round(self.generic_penalty, 6),
            "stage_c_repair_penalty": round(self.repair_penalty, 6),
            "stage_c_hubness_penalty": round(self.hubness_penalty, 6),
            "stage_c_cycle_penalty": round(self.cycle_penalty, 6),
            "stage_c_selection_reason": self.selection_reason,
        }


@dataclass(frozen=True)
class StageCSelectionDecision:
    candidate: StageCCandidate
    decision: str
    reason: str
    objective: StageCObjectiveBreakdown

