"""Route modules for the current local operator API resource groups.

All GET handlers are projection-only. Startup reconciliation and explicit
recovery retain responsibility for durable owner-state transitions.
"""

from __future__ import annotations
