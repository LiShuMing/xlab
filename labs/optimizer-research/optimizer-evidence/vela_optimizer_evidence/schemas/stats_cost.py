"""Statistics and Cost model schemas (DESIGN.md Section 6.4)."""

from enum import Enum

from pydantic import BaseModel, Field

from vela_optimizer_evidence.schemas.base import Evidence


class StatsGranularity(str, Enum):
    """Statistics granularity levels."""

    UNKNOWN = "unknown"
    TABLE = "table"
    COLUMN = "column"
    PARTITION = "partition"
    HISTOGRAM = "histogram"


class StatisticsInfo(BaseModel):
    """Statistics schema (DESIGN.md Section 6.4)."""

    stats_source: str = Field(..., description="Statistics collection source")
    stats_objects: list[str] = Field(
        default_factory=list, description="Statistics objects collected"
    )
    stats_granularity: StatsGranularity = Field(
        StatsGranularity.COLUMN, description="Granularity of statistics"
    )
    storage_location: str | None = Field(None, description="Where statistics are stored")
    collection_trigger: str | None = Field(None, description="What triggers statistics collection")
    collection_scheduler: str | None = Field(None, description="How collection is scheduled")
    operator_estimation_logic: str | None = Field(
        None, description="How stats are used for cardinality estimation"
    )
    uncertain_points: list[str] = Field(default_factory=list, description="Points needing review")
    evidence: list[Evidence] = Field(
        default_factory=list, description="Evidence supporting this analysis"
    )


class CostModel(BaseModel):
    """Cost schema (DESIGN.md Section 6.4)."""

    cost_formula_location: str | None = Field(None, description="Where cost formulas are defined")
    cost_dimensions: list[str] = Field(
        default_factory=list, description="Cost dimensions considered"
    )
    operator_costs: dict[str, str] = Field(
        default_factory=dict, description="Cost formula per operator"
    )
    uncertain_points: list[str] = Field(default_factory=list, description="Points needing review")
    evidence: list[Evidence] = Field(
        default_factory=list, description="Evidence supporting this analysis"
    )
