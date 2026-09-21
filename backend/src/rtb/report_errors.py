"""Pure report error hierarchy shared with the tester compatibility package."""


class TesterError(Exception):
    """Base class for typed tester errors."""


class ReportParseError(TesterError):
    """A native report could not be parsed completely and safely."""
