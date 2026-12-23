"""A lease and the protected publication live in one transactional authority."""
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace

from .resume import Budget, decide


@dataclass(frozen=True)
class Ticket:
    tenant: str
    workspace: str
    owner: str
    epoch: int
    until: int

    @property
    def key(self):
        return self.tenant, self.workspace


@contextmanager
def writer(path):
    # Acquire the write lock before sampling the authority clock. No remote I/O here.
    with closing(sqlite3.connect(path, timeout=15)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        now, = db.execute("SELECT tick FROM clock").fetchone()
        yield db, now


def create(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE clock(tick INTEGER NOT NULL);
            INSERT INTO clock VALUES(32);
            CREATE TABLE leases(
                tenant TEXT, workspace TEXT, owner TEXT, epoch INTEGER, until_tick INTEGER,
                PRIMARY KEY(tenant, workspace));
            CREATE TABLE evidence(
                tenant TEXT, workspace TEXT, operation TEXT, deadline INTEGER, attempts INTEGER,
                authorized INTEGER, available INTEGER, phase TEXT, local_receipt INTEGER,
                reserved INTEGER, published INTEGER,
                PRIMARY KEY(tenant, workspace));
            CREATE TABLE history(
                seq INTEGER PRIMARY KEY, tenant TEXT, workspace TEXT, tick INTEGER,
                owner TEXT, epoch INTEGER, event TEXT);
        """)


def advance(path, tick):
    """The controller alone advances a deterministic shared clock."""
    with writer(path) as (db, now):
        if tick < now:
            raise ValueError("clock moved backwards")
        db.execute("UPDATE clock SET tick=?", (tick,))


def read(db, key):
    row = db.execute("SELECT owner,epoch,until_tick FROM leases WHERE tenant=? AND workspace=?",
                     key).fetchone()
    return Ticket(*key, *row) if row else None


def snapshot(path, key):
    with closing(sqlite3.connect(path)) as db:
        return read(db, key)


def record(db, ticket, now, event):
    db.execute("INSERT INTO history(tenant,workspace,tick,owner,epoch,event) VALUES(?,?,?,?,?,?)",
               (*ticket.key, now, ticket.owner, ticket.epoch, event))


def acquire(path, key, owner, observed, *, ttl=4, before_commit=None):
    """A stale scan loses even when the newer lease has also expired."""
    with writer(path) as (db, now):
        current = read(db, key)
        if current != observed or (current and now < current.until):
            return None
        ticket = Ticket(*key, owner, current.epoch + 1 if current else 1, now + ttl)
        db.execute("""INSERT INTO leases VALUES(?,?,?,?,?)
                      ON CONFLICT(tenant,workspace) DO UPDATE SET owner=excluded.owner,
                      epoch=excluded.epoch, until_tick=excluded.until_tick""",
                   (*key, owner, ticket.epoch, ticket.until))
        record(db, ticket, now, "takeover" if current else "acquire")
        if before_commit:
            before_commit()
        return ticket


def valid(db, ticket, now):
    return now < ticket.until and read(db, ticket.key) == ticket


def renew(path, ticket, ttl=4):
    with writer(path) as (db, now):
        if not valid(db, ticket, now):
            return None
        renewed = replace(ticket, until=max(ticket.until, now + ttl))
        db.execute("UPDATE leases SET until_tick=? WHERE tenant=? AND workspace=?",
                   (renewed.until, *ticket.key))
        record(db, ticket, now, "renew")
        return renewed


def stage(path, ticket, state, budget, *, authorized=True, available=True, local_receipt=False):
    """Import a frozen operation and the original remaining budget exactly once."""
    with writer(path) as (db, now):
        if not valid(db, ticket, now):
            return False
        db.execute("INSERT INTO evidence VALUES(?,?,?,?,?,?,?,?,?,NULL,NULL)",
                   (*ticket.key, state.operation, budget.deadline, budget.attempts,
                    authorized, available, state.phase, local_receipt))
        record(db, ticket, now, "checkpoint")
        return True


def reserve(path, ticket, state):
    """Reserve a query before leaving the database. Never hold a lock over lookup."""
    with writer(path) as (db, now):
        if not valid(db, ticket, now):
            return "fenced"
        row = db.execute("""SELECT deadline,attempts,authorized,available,phase,local_receipt
                            FROM evidence WHERE tenant=? AND workspace=? AND operation=?""",
                         (*ticket.key, state.operation)).fetchone()
        if not row:
            return "unrelated"
        deadline, attempts, allowed, available, phase, local_receipt = row
        budget = Budget(deadline, attempts)
        action = decide(replace(state, phase=phase), budget, now,
                        authorized=allowed, can_lookup=available)
        if action in {"lookup", "hold"} and local_receipt:
            action = "local"
        if action == "lookup":
            db.execute("UPDATE evidence SET attempts=?, reserved=? WHERE tenant=? AND workspace=?",
                       (budget.consume(now).attempts, ticket.epoch, *ticket.key))
        record(db, ticket, now, action)
        return action


def publish(path, ticket, operation):
    """The resource owner checks the fence in the same transaction as publication."""
    with writer(path) as (db, now):
        if not valid(db, ticket, now):
            return False
        changed = db.execute("""UPDATE evidence SET phase='accepted', published=?
            WHERE tenant=? AND workspace=? AND operation=? AND authorized=1 AND deadline>?
            AND phase IN ('submitting','unknown') AND (local_receipt=1 OR reserved=?)""",
            (ticket.epoch, *ticket.key, operation, now, ticket.epoch)).rowcount
        if changed:
            record(db, ticket, now, "publish")
        return bool(changed)


def report(path, key):
    with closing(sqlite3.connect(path)) as db:
        phase, attempts, published = db.execute(
            "SELECT phase,attempts,published FROM evidence WHERE tenant=? AND workspace=?", key
        ).fetchone()
        events = db.execute("""SELECT tick,owner,epoch,event FROM history
                               WHERE tenant=? AND workspace=? ORDER BY seq""", key).fetchall()
    return {"phase": phase, "attempts_left": attempts, "published_epoch": published,
            "history": events}
