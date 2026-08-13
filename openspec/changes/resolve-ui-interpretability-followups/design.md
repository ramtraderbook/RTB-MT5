# Design

Keep interpretation at the React presentation boundary. Derive report groups
from existing report metadata, render catalogue request state independently of
dossier state, expose comparison provenance as visible table/body content, and
use a shared display formatter for underscore-backed enum values. Drawdown
labels must name the measured series; no missing equity or intratrade series is
to be inferred.

Tests exercise the affected views with representative typed fixtures. Raw API
values remain unchanged and are only transformed when rendered.
