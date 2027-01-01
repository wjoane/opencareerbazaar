"""MergeStrategy protocol."""

from __future__ import annotations

from typing import ClassVar, Protocol

from ..contracts import ClusterMember, MergedCluster
from ..enums import MatchReason


class MergeStrategy(Protocol):
    """Reduce a list of cluster members to one MergedCluster.

    Implementations are pure: same input → same output. The chosen
    strategy's ``name`` is persisted on ``job_clusters.merge_strategy``
    so future migrations to a different strategy are observable per
    cluster.
    """

    name: ClassVar[str]

    def merge(
        self,
        members: list[ClusterMember],
        *,
        match_reason: MatchReason,
    ) -> MergedCluster: ...
