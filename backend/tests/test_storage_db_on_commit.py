import logging

import pytest

from rtb.storage.db import connect, on_commit, transaction


def test_callbacks_wait_for_outer_commit_and_failures_are_logged(caplog):
    conn = connect(":memory:")
    seen = []
    try:
        conn.execute("CREATE TABLE callback_test (value INTEGER)")
        with caplog.at_level(logging.ERROR):
            with transaction(conn):
                conn.execute("INSERT INTO callback_test VALUES (1)")
                with transaction(conn):
                    on_commit(conn, lambda: seen.append("nested"))
                on_commit(conn, lambda: 1 / 0)
                on_commit(conn, lambda: seen.append("after"))
                assert seen == []
        assert seen == ["nested", "after"]
        assert conn.execute("SELECT value FROM callback_test").fetchall() == [(1,)]
        assert "callback" in caplog.text.lower()
    finally:
        conn.close()


def test_rollback_discards_callback_and_immediate_runs():
    conn = connect(":memory:")
    seen = []
    try:
        on_commit(conn, lambda: seen.append("immediate"))
        with pytest.raises(ValueError), transaction(conn):
            on_commit(conn, lambda: seen.append("rolled back"))
            raise ValueError("rollback")
        with transaction(conn):
            pass
        assert seen == ["immediate"]
    finally:
        conn.close()


@pytest.mark.parametrize("error", [KeyboardInterrupt, SystemExit, GeneratorExit])
def test_callback_baseexception_propagates_after_commit(error):
    conn = connect(":memory:")
    try:
        conn.execute("CREATE TABLE callback_test (value INTEGER)")
        def interrupt():
            raise error("stop")
        with pytest.raises(error), transaction(conn):
            conn.execute("INSERT INTO callback_test VALUES (1)")
            on_commit(conn, interrupt)
        assert conn.execute("SELECT value FROM callback_test").fetchall() == [(1,)]
    finally:
        conn.close()


def test_mid_body_commit_and_reentry_preserve_callbacks():
    conn = connect(":memory:")
    seen = []
    try:
        with transaction(conn):
            on_commit(conn, lambda: seen.append("before"))
            conn.commit()
            with transaction(conn):
                on_commit(conn, lambda: seen.append("nested"))
            assert seen == []
        assert seen == ["before", "nested"]
    finally:
        conn.close()


def test_external_transaction_defers_callback(caplog):
    conn = connect(":memory:")
    seen = []
    try:
        conn.execute("BEGIN")
        with caplog.at_level(logging.INFO):
            on_commit(conn, lambda: seen.append("called"))
        conn.commit()
        assert seen == []
        assert "backfill" in caplog.text.lower()
    finally:
        conn.close()
