"""Smoke test for Phase 1 (PR1): scaffolding & toolchain.

Proves the `rtb` package is importable from `backend/src` via the
`pythonpath` configured in `pyproject.toml`, and that pytest itself is
wired up correctly. Real behavioral tests (client, registry, permissions,
account-mode) land in PR2-PR5.
"""

import rtb


def test_rtb_package_imports() -> None:
    assert rtb.__version__ == "1.0.0"


def test_rtb_subpackages_import() -> None:
    import rtb.mcp
    import rtb.mt5client
    import rtb.permissions
    import rtb.registry

    assert rtb.mt5client is not None
    assert rtb.registry is not None
    assert rtb.permissions is not None
    assert rtb.mcp is not None
