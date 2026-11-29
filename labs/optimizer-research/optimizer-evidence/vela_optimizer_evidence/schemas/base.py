from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class EvidenceType(str, Enum):
    """Type of evidence supporting a conclusion."""

    SOURCE_CODE = "source_code"
    DOCUMENTATION = "documentation"
    TEST = "test"
    COMMENT = "comment"
    CONFIG = "config"


class Evidence(BaseModel):
    """Evidence linking a conclusion to source material."""

    verification_status: Literal["unverified", "reviewed"] = "unverified"
    source_sha256: str | None = None
    file_path: str = Field(..., description="Path to the source file")
    description: str = Field(..., description="What this evidence demonstrates")
    line_start: int | None = Field(None, description="Starting line number")
    line_end: int | None = Field(None, description="Ending line number")
    evidence_type: EvidenceType = Field(EvidenceType.SOURCE_CODE, description="Type of evidence")
    commit_hash: str | None = Field(None, description="Git commit hash")
    url: str | None = Field(None, description="URL to documentation or external source")
