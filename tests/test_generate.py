import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from generate import Generator, check  # noqa: E402


def _build(tmp_path, seed=1):
    gen = Generator(n_users=80, seed=seed, now=datetime(2026, 1, 1))
    gen.build()
    path = tmp_path / f"db_{seed}.sqlite"
    gen.write(path)
    return gen, path


def test_every_table_populated_and_integrity_holds(tmp_path):
    gen, path = _build(tmp_path)
    assert all(rows for rows in gen.rows.values())
    assert check(path) == {name: 0 for name in check(path)}


def test_same_seed_gives_identical_data(tmp_path):
    a, _ = _build(tmp_path, seed=5)
    b, _ = _build(tmp_path, seed=5)
    assert a.rows == b.rows


def test_older_tasks_are_completed_more_often(tmp_path):
    _, path = _build(tmp_path)
    con = sqlite3.connect(path)
    old, new = con.execute("""
        SELECT AVG(CASE WHEN created_at <  '2025-07-01' THEN completed END),
               AVG(CASE WHEN created_at >= '2025-10-01' THEN completed END)
        FROM tasks WHERE parent_task_id IS NULL""").fetchone()
    assert old > new


def test_emails_unique(tmp_path):
    gen, _ = _build(tmp_path)
    emails = [u[3] for u in gen.rows["users"]]
    assert len(emails) == len(set(emails))
