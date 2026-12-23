"""Lost acknowledgement with independent local SQLite commits.

The receiver deliberately permits duplicate writes. Recovery only looks up
the original operation. Everything lives in a temporary directory.
"""
import argparse
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


def prepare(root):
    with closing(sqlite3.connect(root / "caller.sqlite3")) as db:
        db.execute("CREATE TABLE ledger (op TEXT PRIMARY KEY, state TEXT NOT NULL)")
    with closing(sqlite3.connect(root / "receiver.sqlite3")) as db:
        db.execute("CREATE TABLE deliveries (op TEXT NOT NULL)")


def submit_once(root, op, *, lose_reply=True, on_commit=None):
    """Persist intent before dispatch. Only this function writes to the receiver."""
    with closing(sqlite3.connect(root / "caller.sqlite3")) as caller:
        with caller:
            caller.execute("INSERT INTO ledger VALUES (?, 'submitting')", (op,))
        if on_commit is not None:
            on_commit("intent")

        with closing(sqlite3.connect(root / "receiver.sqlite3")) as receiver:
            with receiver:
                receiver.execute("INSERT INTO deliveries VALUES (?)", (op,))
        if on_commit is not None:
            on_commit("receiver")

        # Simulate a timeout after the receiver has committed independently.
        state = "unknown" if lose_reply else "accepted"
        with caller:
            caller.execute("UPDATE ledger SET state=? WHERE op=?", (state, op))
        if on_commit is not None:
            on_commit("receipt")


def lookup_count(root, op):
    """Read the synthetic receiver through a read-only database connection."""
    uri = (root / "receiver.sqlite3").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as receiver:
        return receiver.execute(
            "SELECT count(*) FROM deliveries WHERE op=?", (op,)
        ).fetchone()[0]


def status(root, op):
    with closing(sqlite3.connect(root / "caller.sqlite3")) as caller:
        row = caller.execute("SELECT state FROM ledger WHERE op=?", (op,)).fetchone()
        if row is None:
            raise KeyError(op)
        return row[0]


def reconcile(root, op, *, can_query=True):
    """A missing receipt never authorizes another submission."""
    state = status(root, op)
    if state == "accepted" or not can_query:
        return state
    if lookup_count(root, op) == 1:
        with closing(sqlite3.connect(root / "caller.sqlite3")) as caller:
            with caller:
                caller.execute(
                    "UPDATE ledger SET state='accepted' "
                    "WHERE op=? AND state IN ('submitting', 'unknown')", (op,)
                )
    return status(root, op)


def main():
    parser = argparse.ArgumentParser(description="模拟接收端已提交、调用方丢失回执后的恢复")
    parser.add_argument("--no-query", action="store_true", help="关闭原操作查询，保留未知状态")
    args = parser.parse_args()
    with TemporaryDirectory() as path:
        root = Path(path)
        op = "demo-42"
        prepare(root)
        submit_once(root, op)
        print(f"before restart: {status(root, op)}, writes={lookup_count(root, op)}")
        # No open handles or in-memory task state pass to recovery.
        result = reconcile(root, op, can_query=not args.no_query)
        print(f"after restart: {result}, writes={lookup_count(root, op)}")


if __name__ == "__main__":
    main()
