from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.matching import ProfileMatchFilter
from app.schemas.clusters import ClusterFilters


class MatchFilterResponse(BaseModel):
    profile_id: uuid.UUID
    filters: ClusterFilters
    updated_at: datetime

    @classmethod
    def from_model(
        cls, model: ProfileMatchFilter, filters: ClusterFilters
    ) -> "MatchFilterResponse":
        return cls(
            profile_id=model.profile_id,
            filters=filters,
            updated_at=model.updated_at,
        )
