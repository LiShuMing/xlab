from enum import Enum

from pydantic import BaseModel, Field

from vela_optimizer_evidence.schemas.base import Evidence


class PropertyType(str, Enum):
    """Property classification type (DESIGN.md Section 6.3)."""

    UNKNOWN = "unknown"
    LOGICAL = "logical"
    PHYSICAL = "physical"


class TraitProperty(BaseModel):
    """Trait/Property schema (DESIGN.md Section 6.3)."""

    property_name: str = Field(..., description="Property name")
    property_type: PropertyType = Field(..., description="Logical or physical property")
    representation: str | None = Field(None, description="How property is represented in code")
    propagation_logic: str | None = Field(
        None, description="How property propagates through operators"
    )
    enforcer: str | None = Field(None, description="Enforcer operator for this property")
    where_used: list[str] = Field(default_factory=list, description="Operators using this property")
    impact_on_search: str | None = Field(None, description="How property affects search space")
    evidence: list[Evidence] = Field(
        default_factory=list, description="Evidence supporting this analysis"
    )
    confidence: str = Field(
        "medium", description="Confidence level of the analysis: high, medium, low, unknown"
    )
    uncertain_points: list[str] = Field(
        default_factory=list, description="Points needing manual review"
    )
