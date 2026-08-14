"""Typed refusals for the research-request boundary."""


class ResearchRequestError(ValueError):
    pass


class ResearchRequestConflictError(ResearchRequestError):
    pass


class ResearchTargetRejectedError(ResearchRequestError):
    pass


class ResearchRequestValidationError(ResearchRequestError):
    pass


__all__ = [
    "ResearchRequestConflictError",
    "ResearchRequestError",
    "ResearchRequestValidationError",
    "ResearchTargetRejectedError",
]
