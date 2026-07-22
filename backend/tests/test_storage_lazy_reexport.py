"""Tests for `rtb.storage`'s PEP 562 lazy module `__getattr__` (bugfix,
`jd-fix-round-1` FIX-7, change `phase-8a-web-api`; pinned here as part of
`jd-fix-round-2` C3, since no prior test exercised the mechanism itself
directly -- only its downstream effect of keeping `rtb.tester` out of
`sys.modules`, in
`test_permissions.py::TestApiModuleCoveredByStructuralScan::test_importing_rtb_api_app_does_not_load_rtb_tester_at_runtime`).

Covers both the positive path (each of the four lazily re-exported names
resolves, via `__getattr__`, to the SAME object `rtb.storage.ingest`
itself defines -- not a copy) and the negative path (a genuinely unknown
attribute still raises a normal `AttributeError`, proving `__getattr__`
does not swallow every miss)."""

from __future__ import annotations

import pytest


class TestLazyIngestReexportPositivePath:
    def test_lazy_names_resolve_to_the_same_objects_as_ingest_module(self) -> None:
        import rtb.storage as storage_pkg
        import rtb.storage.ingest as ingest_module

        assert storage_pkg.IngestResult is ingest_module.IngestResult
        assert storage_pkg.StrategyBinding is ingest_module.StrategyBinding
        assert storage_pkg.ingest_report is ingest_module.ingest_report
        assert storage_pkg.run_hash is ingest_module.run_hash

    def test_from_import_form_resolves_to_the_same_objects(self) -> None:
        from rtb.storage import IngestResult, StrategyBinding, ingest_report, run_hash
        from rtb.storage.ingest import (
            IngestResult as IngestResultDirect,
        )
        from rtb.storage.ingest import (
            StrategyBinding as StrategyBindingDirect,
        )
        from rtb.storage.ingest import (
            ingest_report as ingest_report_direct,
        )
        from rtb.storage.ingest import (
            run_hash as run_hash_direct,
        )

        assert IngestResult is IngestResultDirect
        assert StrategyBinding is StrategyBindingDirect
        assert ingest_report is ingest_report_direct
        assert run_hash is run_hash_direct


class TestLazyIngestReexportNegativePath:
    def test_unknown_attribute_raises_attribute_error(self) -> None:
        import rtb.storage as storage_pkg

        with pytest.raises(AttributeError, match="does_not_exist"):
            storage_pkg.does_not_exist  # noqa: B018 -- attribute access is the point of the test


class TestLazyIngestReexportDir:
    """C4: `__dir__` merges the module's own globals with the four
    lazily re-exported names -- introspection-only, no behavior change."""

    def test_dir_surfaces_the_four_lazy_names(self) -> None:
        import rtb.storage as storage_pkg

        names = dir(storage_pkg)

        for lazy_name in ("IngestResult", "StrategyBinding", "ingest_report", "run_hash"):
            assert lazy_name in names

    def test_dir_still_surfaces_eagerly_bound_names(self) -> None:
        import rtb.storage as storage_pkg

        names = dir(storage_pkg)

        assert "connect" in names
        assert "StorageError" in names


class TestNewerStorageErrorsAreEagerlyReexported:
    """Judgment Day forensic R2 fix (change `phase-3-jd-r2-followups`,
    FIX-3): `BaselineLineageMismatchError`, `StrategyBindingMismatchError`,
    and `TransactionLockError` were added to `rtb.storage.errors.__all__`
    but never added to `rtb.storage`'s own eager `from rtb.storage.errors
    import (...)` block/`__all__` -- unlike every OLDER `StorageError`
    subclass, which IS re-exported at package level. `from rtb.storage
    import TransactionLockError` raised `AttributeError`. These three are
    plain eager errors like their siblings -- NOT routed through the lazy
    `__getattr__` (which is reserved for the four `rtb.storage.ingest`
    names only)."""

    def test_from_import_form_succeeds_and_resolves_to_the_same_objects(self) -> None:
        from rtb.storage import (
            BaselineLineageMismatchError,
            StrategyBindingMismatchError,
            TransactionLockError,
        )
        from rtb.storage.errors import (
            BaselineLineageMismatchError as BaselineLineageMismatchErrorDirect,
        )
        from rtb.storage.errors import (
            StrategyBindingMismatchError as StrategyBindingMismatchErrorDirect,
        )
        from rtb.storage.errors import (
            TransactionLockError as TransactionLockErrorDirect,
        )

        assert BaselineLineageMismatchError is BaselineLineageMismatchErrorDirect
        assert StrategyBindingMismatchError is StrategyBindingMismatchErrorDirect
        assert TransactionLockError is TransactionLockErrorDirect

    def test_module_attribute_access_resolves_to_the_same_objects(self) -> None:
        import rtb.storage as storage_pkg
        import rtb.storage.errors as errors_module

        assert (
            storage_pkg.BaselineLineageMismatchError is errors_module.BaselineLineageMismatchError
        )
        assert (
            storage_pkg.StrategyBindingMismatchError is errors_module.StrategyBindingMismatchError
        )
        assert storage_pkg.TransactionLockError is errors_module.TransactionLockError

    def test_names_are_present_in_storage_package_all(self) -> None:
        import rtb.storage as storage_pkg

        assert "BaselineLineageMismatchError" in storage_pkg.__all__
        assert "StrategyBindingMismatchError" in storage_pkg.__all__
        assert "TransactionLockError" in storage_pkg.__all__
