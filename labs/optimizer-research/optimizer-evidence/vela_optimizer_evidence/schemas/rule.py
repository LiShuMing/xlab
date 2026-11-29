from enum import Enum

from pydantic import BaseModel, Field

from vela_optimizer_evidence.schemas.base import Evidence


class RuleCategory(str, Enum):
    """Rule classification category (DESIGN.md Section 6.2)."""

    RBO = "rbo"
    CBO = "cbo"
    SCALAR = "scalar"
    POST_OPT = "post_opt"
    IMPLICIT = "implicit"


class ImplementationType(str, Enum):
    """How explicitly a rule is implemented (DESIGN.md Section 9)."""

    UNKNOWN = "unknown"
    EXPLICIT = "explicitly_implemented"
    IMPLICIT = "implicitly_implemented"
    FRAMEWORK_PROVIDED = "framework_provided"
    NOT_APPLICABLE = "not_applicable"


class Rule(BaseModel):
    """Rule schema (DESIGN.md Section 6.2)."""

    rule_id: str = Field(..., description="Unique rule identifier")
    rule_name: str = Field(..., description="Human-readable rule name")
    engine: str = Field(..., description="Engine this rule belongs to")
    rule_category: RuleCategory = Field(..., description="Rule type classification")
    implementation_type: ImplementationType = Field(
        ImplementationType.EXPLICIT, description="Implementation explicitness"
    )
    lifecycle_stage: str | None = Field(
        None, description="When this rule fires in optimizer lifecycle"
    )
    source_files: list[str] = Field(
        default_factory=list, description="Source files implementing this rule"
    )
    registration_points: list[str] = Field(
        default_factory=list, description="Where rule is registered"
    )
    trigger_pattern: str | None = Field(None, description="Pattern that triggers this rule")
    preconditions: list[str] = Field(
        default_factory=list, description="Preconditions for rule application"
    )
    transformation_logic: str | None = Field(None, description="What the rule transforms")
    input_operators: list[str] = Field(default_factory=list, description="Input operator types")
    output_operators: list[str] = Field(default_factory=list, description="Output operator types")
    relational_algebra_form: str | None = Field(None, description="Relation algebra expression")
    depends_on_stats: bool | None = Field(False, description="Whether rule uses statistics")
    depends_on_cost: bool | None = Field(False, description="Whether rule uses cost model")
    depends_on_property: bool | None = Field(
        False, description="Whether rule uses physical properties"
    )
    examples: list[str] = Field(default_factory=list, description="Example transformations")
    confidence: str = Field("medium", description="Confidence level: high, medium, low, unknown")
    uncertain_points: list[str] = Field(
        default_factory=list, description="Points needing manual review"
    )
    evidence: list[Evidence] = Field(
        default_factory=list, description="Evidence supporting this analysis"
    )
