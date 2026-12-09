#!/usr/bin/env python3
"""Recompute each existing freeze's total miss the way the freeze gate does, into a report.

Writes data/freeze_total_miss_baseline.json. It reads the freeze records and never edits them.
For each record the z-source file (data/contested_observables_closure.json) is taken from git
history only when a blob reproduces the record's pin. When no blob reproduces the pin, the
nearest committed version is used and the entry says so ("pin_reproduced": false). The freeze
gate (scripts/build_toe_gap_closure.py freeze_gate) still refuses on a record whose pin is not
reproduced.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_toe_gap_closure as gap  # noqa: E402

OUT = ROOT / "data" / "freeze_total_miss_baseline.json"
# Records that live only in git history: id, git ref:path.
HISTORIC = [("TOE-PREREG-20260806", "0e4e65c8^:predictions/toe_prereg_freeze.json")]


def _git(*args: str) -> bytes | None:
    try:
        return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.DEVNULL)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def _forms(raw: bytes) -> set[str]:
    lf = gap._lf_bytes(raw)
    return {
        hashlib.sha256(raw).hexdigest(),
        hashlib.sha256(lf).hexdigest(),
        hashlib.sha256(lf.replace(b"\n", b"\r\n")).hexdigest(),
    }


def _entry(record: dict, record_path: str) -> dict:
    pin = next((f for f in record.get("files") or [] if f.get("path") == gap.MISS_Z_SOURCE), None)
    out: dict = {
        "freeze_id": record.get("freeze_id"),
        "frozen_at": record.get("frozen_at"),
        "record": record_path,
        "pin_sha256": pin.get("sha256") if pin else None,
    }
    commits = (_git("log", "--format=%H %cI", "--", gap.MISS_Z_SOURCE) or b"").decode().split("\n")
    raw = None
    used = None
    want = {pin.get("sha256"), pin.get("sha256_lf")} - {None} if pin else set()
    for line in commits:
        if not line.strip():
            continue
        sha = line.split()[0]
        blob = _git("show", f"{sha}:{gap.MISS_Z_SOURCE}")
        if blob is not None and want & _forms(blob):
            raw, used = blob, f"git {sha[:8]}"
            break
    out["pin_reproduced"] = raw is not None
    if raw is None:
        # Nearest committed version at or before frozen_at (else the newest committed).
        frozen_at = str(record.get("frozen_at") or "")
        for line in commits:
            if not line.strip():
                continue
            sha, when = line.split()[:2]
            if when <= frozen_at or not frozen_at:
                raw = _git("show", f"{sha}:{gap.MISS_Z_SOURCE}")
                used = f"git {sha[:8]} (nearest committed at or before frozen_at; the pin was not found in git)"
                break
    if raw is None:
        out["total_miss"] = None
        out["note"] = "no committed z-source version found"
        return out
    fill, fill_sha = gap.load_z_fill_sources()
    out["z_source_used"] = used
    out["total_miss"] = gap.total_miss_from_closure_bytes(raw, fill, fill_sha)
    # What the freeze gate would use for this record today: reproduced from its pin, ratified by
    # Damian (not reproduced), or nothing (a new freeze against it is refused).
    ratified = gap.load_ratification(record, ROOT)
    out["pin_ratified_by_damian"] = ratified is not None
    if not out["pin_reproduced"]:
        out["gate_baseline"] = (
            {
                "sum_z2": ratified["sum_z2"],
                "basis": "ratified by Damian Dec 9, 2026, not reproduced",
            }
            if ratified
            else {"sum_z2": None, "basis": "not reproducible and not ratified; a new freeze is refused"}
        )
    else:
        out["gate_baseline"] = {"sum_z2": out["total_miss"]["sum_z2"], "basis": "reproduced from the pin"}
    return out


def main() -> int:
    entries = []
    for fid, ref in HISTORIC:
        blob = _git("show", ref)
        if blob is not None:
            entries.append(_entry(json.loads(blob.decode("utf-8")), f"git {ref}"))
    for path in sorted((ROOT / "predictions").glob("toe_prereg_freeze*.json")):
        entries.append(_entry(json.loads(path.read_text(encoding="utf-8")), path.relative_to(ROOT).as_posix()))
    doc = {
        "title": "Total miss (sum of z^2) of each existing freeze, computed as the freeze gate does",
        "approved": "approved by Damian Dec 9, 2026",
        "rule": gap.MISS_RULE_NOTE,
        "method": gap.MISS_METHOD,
        "z_definition": gap.MISS_Z_SOURCE_NOTE,
        "note": (
            "Existing freeze records are not edited. Their predictions are the `computed` values in the "
            "z-source file named by each record's pin. The measurements behind the filled z come from "
            f"{gap.MISS_Z_FILL_SOURCE}, which no earlier record pins."
        ),
        "freezes": entries,
    }
    OUT.write_text(json.dumps(doc, indent=2, allow_nan=False), encoding="utf-8")
    for e in entries:
        t = e.get("total_miss") or {}
        print(
            e["freeze_id"],
            "pin_reproduced=", e["pin_reproduced"],
            "sum_z2=", t.get("sum_z2"),
            "n=", t.get("prediction_count"),
            "of", t.get("observable_count"),
            "gate baseline:", e.get("gate_baseline"),
        )
    tt = (entries[-1].get("total_miss") or {}).get("tension_totals") if entries else None
    if tt:
        print(
            "tension reference totals:",
            {k: tt[k] for k in ("gate_total", "with_combined_references", "with_individual_references")},
        )
    print("Wrote", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
