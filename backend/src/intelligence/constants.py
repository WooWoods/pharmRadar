from enum import StrEnum


class DocType(StrEnum):
    """Heterogeneous evidence document types."""

    PUBMED = "PUBMED"
    PREPRINT = "PREPRINT"
    SEC_FILING = "SEC_FILING"
    CONFERENCE = "CONFERENCE"
    WECHAT_NEWS = "WECHAT_NEWS"
    REGULATORY = "REGULATORY"
    PATENT = "PATENT"
    HKEX_FILING = "HKEX_FILING"
    CNINFO_FILING = "CNINFO_FILING"
    PIPELINE_SNAPSHOT = "PIPELINE_SNAPSHOT"


class EvidenceTier(StrEnum):
    """Source reliability classification."""

    L1 = "L1"
    L2 = "L2"
    L3 = "L3"
    L4 = "L4"


class EventType(StrEnum):
    """R&D and commercial radar event types."""

    APPROVAL = "APPROVAL"
    PHASE_ADVANCE = "PHASE_ADVANCE"
    RESULT_READOUT = "RESULT_READOUT"
    TRIAL_TERMINATED = "TRIAL_TERMINATED"
    SAFETY_HOLD = "SAFETY_HOLD"
    BD_DEAL = "BD_DEAL"
    DISCOVERY = "DISCOVERY"


class EventSeverity(StrEnum):
    """Radar event importance tier."""

    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
