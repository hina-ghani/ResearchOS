"""Shared by both tests: a throw-away library, and the arithmetic for the results."""
import json
import random
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from app import config, database  # noqa: E402

METHODS = {"keyword": "Keyword search (baseline)", "meaning": "Meaning search", "hybrid": "Both combined", "best": "Both combined + close reading"}


def empty_library():
    """Work in a temporary folder, so a test never touches your own papers."""
    config.DATA = Path(tempfile.mkdtemp(prefix="workspace-test-"))
    database.create_tables()
    with database.connect() as db:
        db.execute("INSERT INTO users (id, name, email, password_hash) VALUES (1, 'Test', 'test', '-')")


def share(values):
    values = list(values)
    return round(100 * sum(values) / len(values), 1) if values else None


def difference(before, after, rounds=2000):
    """How much better "after" is than "before" on the same questions, with a 95% interval (bootstrap)."""
    pairs, pick = list(zip(before, after)), random.Random(1)
    gaps = sorted(100 * sum(a - b for b, a in pick.choices(pairs, k=len(pairs))) / len(pairs) for _ in range(rounds))
    return {"points": round(100 * sum(a - b for b, a in pairs) / len(pairs), 1), "from": round(gaps[int(rounds * 0.025)], 1), "to": round(gaps[int(rounds * 0.975)], 1)}


def save(name, results):
    path = HERE / "results" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved in eval/results/{name}")
