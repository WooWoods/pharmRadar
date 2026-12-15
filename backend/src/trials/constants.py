from enum import StrEnum


class EndpointType(StrEnum):
    """Structured clinical trial endpoint classification."""

    OS = "OS"
    PFS = "PFS"
    ORR = "ORR"
    DOR = "DOR"
    CR = "CR"
    TRAE = "TRAE"
    OTHER = "OTHER"


class TrialDrugRole(StrEnum):
    """Role of a linked drug within a specific clinical trial."""

    EXPERIMENTAL = "EXPERIMENTAL"
    COMPARATOR = "COMPARATOR"
    BACKBONE = "BACKBONE"
    UNKNOWN = "UNKNOWN"


class ErrorCode(StrEnum):
    """Domain error codes for clinical trials."""

    TRIAL_NOT_FOUND = "TRIAL_NOT_FOUND"
