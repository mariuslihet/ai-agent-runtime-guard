"""SQLite event store and independently anchored hash-chain audit ledger."""

import hashlib
import json
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def uid():
    return uuid.uuid4().hex


def redact(value, secrets=()):
    if isinstance(value, dict):
        return {
            k: v
            if k == "first_token_ms"
            and (v is None or type(v) in {int, float} and 0 <= v <= 3600000)
            else "[REDACTED]"
            if re.search(r"secret|password|token|credential|payload|content", k, re.I)
            else redact(v, secrets)
            for k, v in value.items()
        }
    if isinstance(value, (tuple, list)):
        return [redact(v, secrets) for v in value]
    if isinstance(value, str):
        for secret in sorted(secrets, key=len, reverse=True):
            if secret:
                value = value.replace(secret, "[REDACTED]")
        value = re.sub(
            r"(?i)(?:sk-[\w-]{8,}|(?:api[_-]?key|password|secret|token)\s*[:=]\s*[^\s,;]+)",
            "[REDACTED]",
            value,
        )
        return value[:12000]
    return value


class Store:
    def __init__(self, directory):
        self.root = Path(directory).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "runtime.sqlite", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.audit = self.root / "audit.jsonl"
        self.anchor = self.root / "audit-head.json"
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS events (
          seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, run_id TEXT,
          kind TEXT NOT NULL, body TEXT NOT NULL, previous TEXT NOT NULL, digest TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS runs (
          id TEXT PRIMARY KEY, agent TEXT NOT NULL, state TEXT NOT NULL, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS controls (
          scope TEXT NOT NULL, target TEXT NOT NULL, reason TEXT NOT NULL, PRIMARY KEY(scope,target));
        """)
        self.db.commit()
        result = self.verify()
        if not result["valid"]:
            raise RuntimeError("Audit integrity failure: " + result["reason"])

    def append(self, kind, body, run_id=None):
        with self.lock:
            # Detect mutations before extending the ledger. An append is fail-closed.
            check = self.verify()
            if not check["valid"]:
                raise RuntimeError("Audit integrity failure: " + check["reason"])
            row = self.db.execute(
                "SELECT seq,digest FROM events ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            event = {
                "seq": row["seq"] + 1 if row else 1,
                "id": uid(),
                "run_id": run_id,
                "kind": kind,
                "time_ns": time.time_ns(),
                "body": body,
                "previous": row["digest"] if row else "0" * 64,
            }
            event["digest"] = hashlib.sha256(canonical(event).encode()).hexdigest()
            # The authoritative SQLite event contains the exact signed envelope.
            self.db.execute(
                "INSERT INTO events VALUES (?,?,?,?,?,?,?)",
                (
                    event["seq"],
                    event["id"],
                    run_id,
                    kind,
                    canonical(event),
                    event["previous"],
                    event["digest"],
                ),
            )
            self.db.commit()
            with self.audit.open("a", encoding="utf-8") as stream:
                stream.write(canonical(event) + "\n")
                stream.flush()
                import os

                os.fsync(stream.fileno())
            tmp = self.anchor.with_suffix(".tmp")
            tmp.write_text(
                canonical({"seq": event["seq"], "digest": event["digest"]}),
                encoding="utf-8",
            )
            tmp.replace(self.anchor)
            return event["id"]

    def save_run(self, run):
        body = run.public()
        with self.lock:
            self.db.execute(
                "INSERT OR REPLACE INTO runs VALUES (?,?,?,?)",
                (run.id, run.agent, run.state, canonical(body)),
            )
            self.db.commit()

    def events(self, run_id=None):
        with self.lock:
            query = (
                "SELECT body FROM events"
                + (" WHERE run_id=?" if run_id else "")
                + " ORDER BY seq"
            )
            return [
                json.loads(row[0])
                for row in self.db.execute(query, (run_id,) if run_id else ())
            ]

    def runs(self):
        with self.lock:
            return [
                json.loads(row[0])
                for row in self.db.execute("SELECT body FROM runs ORDER BY rowid DESC")
            ]

    def verify(self):
        with self.lock:
            try:
                lines = (
                    [
                        json.loads(line)
                        for line in self.audit.read_text(encoding="utf-8").splitlines()
                    ]
                    if self.audit.exists()
                    else []
                )
                rows = list(self.db.execute("SELECT * FROM events ORDER BY seq"))
                if len(lines) != len(rows):
                    raise ValueError("SQLite/JSONL length mismatch")
                previous = "0" * 64
                for index, (entry, row) in enumerate(zip(lines, rows), 1):
                    envelope = dict(entry)
                    digest = envelope.pop("digest")
                    if envelope["seq"] != index or envelope["previous"] != previous:
                        raise ValueError(f"Sequence/link mismatch at {index}")
                    if (
                        hashlib.sha256(canonical(envelope).encode()).hexdigest()
                        != digest
                    ):
                        raise ValueError(f"Content mutation at {index}")
                    if canonical(entry) != row["body"] or any(
                        entry[k] != row[k]
                        for k in ("seq", "id", "run_id", "kind", "previous", "digest")
                    ):
                        raise ValueError(f"SQLite mutation at {index}")
                    previous = digest
                expected = {"seq": len(lines), "digest": previous}
                if (
                    self.anchor.exists()
                    and json.loads(self.anchor.read_text()) != expected
                ):
                    raise ValueError("Trusted head mismatch; possible tail deletion")
                if lines and not self.anchor.exists():
                    raise ValueError("Missing audit head")
                # Materialized run state must match its last audited state snapshot.
                states = {
                    e["run_id"]: e["body"]["run"] for e in lines if "run" in e["body"]
                }
                run_rows = list(self.db.execute("SELECT * FROM runs"))
                if {row["id"] for row in run_rows} != set(states):
                    raise ValueError("Missing or extra run projection")
                for row in run_rows:
                    body = json.loads(row["body"])
                    if (
                        body != states.get(row["id"])
                        or body["state"] != row["state"]
                        or body["agent"] != row["agent"]
                    ):
                        raise ValueError("Run projection mutation: " + row["id"])
                controls = {
                    (e["body"]["scope"], e["body"]["target"]): e["body"]["reason"]
                    for e in lines
                    if e["kind"] == "scope_halt"
                }
                if controls != {
                    (row[0], row[1]): row[2]
                    for row in self.db.execute("SELECT * FROM controls")
                }:
                    raise ValueError("Scoped control projection mutation")
                return {"valid": True, "entries": len(lines), "head": previous}
            except (ValueError, KeyError, TypeError, OSError) as exc:
                return {"valid": False, "reason": str(exc)}

    def control(self, scope, target, reason):
        with self.lock:
            self.append(
                "scope_halt", {"scope": scope, "target": target, "reason": reason}
            )
            self.db.execute(
                "INSERT OR REPLACE INTO controls VALUES (?,?,?)",
                (scope, target, reason),
            )
            self.db.commit()

    def controls(self):
        # Reconstruct from the ledger, not the mutable projection.
        return {
            (e["body"]["scope"], e["body"]["target"]): e["body"]["reason"]
            for e in self.events()
            if e["kind"] == "scope_halt"
        }

    def close(self):
        self.db.close()
