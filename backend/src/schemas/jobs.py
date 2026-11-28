from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.domain.inputs import Payload


class BatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=100)
    data: Payload


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_id: UUID


class DispatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_id: UUID
    # The trial run being confirmed. It is recorded for traceability only; the
    # batch is the unit of idempotency, so a retry with another run returns the
    # dispatch that was already confirmed.
    run_id: UUID | None = None


class VesselReturn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vessel_ids: list[str] | None = Field(default=None, min_length=1, max_length=500)
