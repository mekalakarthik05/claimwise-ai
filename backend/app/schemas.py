from pydantic import BaseModel, ConfigDict, Field


class ModelSourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_document: str = Field(min_length=1, max_length=300)
    source_page: int = Field(ge=1)


class StructuredAssessmentExplanation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_type: str = Field(min_length=1, max_length=100)
    summary: str = Field(min_length=1, max_length=4000)
    eligibility_status: str = Field(pattern="^(indicated|not_indicated|verification_required|unknown)$")
    reasons: list[str] = Field(max_length=20)
    supporting_sources: list[ModelSourceReference] = Field(max_length=50)
    uncertainties: list[str] = Field(max_length=20)
    abstained: bool
    deterministic_calculation_required: bool


class AnalysisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=4000)
    document_type: str
    key_details: list[str] = Field(max_length=20)
    recommendations: list[str] = Field(max_length=20)
    structured_assessment: StructuredAssessmentExplanation | None = None
