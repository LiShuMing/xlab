"""Engine configuration models for optimizer analysis."""

from pydantic import BaseModel, Field

from vela_optimizer_evidence.schemas import EngineType, OptimizerStyle


class EngineConfig(BaseModel):
    """Configuration for an optimizer engine.

    Contains metadata about the engine's repository, optimizer style,
    and key paths for analysis.
    """

    name: str = Field(..., description="Engine name identifier")
    repo_url: str | None = Field(None, description="Repository URL")
    default_branch: str = Field("main", description="Default git branch")
    engine_type: EngineType = Field(..., description="Engine classification type")
    optimizer_style: OptimizerStyle = Field(..., description="Optimizer architectural style")
    optimizer_dirs: list[str] = Field(
        default_factory=list, description="Directories containing optimizer code"
    )
    main_entry: str | None = Field(None, description="Primary optimizer entry point")
    fallback_paths: list[str] = Field(
        default_factory=list, description="Fallback optimizer paths if primary fails"
    )
    docs_url: str | None = Field(None, description="Documentation URL")
    notes: list[str] = Field(default_factory=list, description="Additional notes about the engine")
