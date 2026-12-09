#!/usr/bin/env python3
"""FSOT prediction monitor — track prereg locks vs near/future data drops.

Offline by default (reads repo artifacts). Optional --online probes public
endpoints (GWOSC, etc.) when network is available.

Schedule (example):
  # weekly offline:
  python scripts/run_prediction_monitor.py
  # fortnightly online:
  python scripts/run_prediction_monitor.py --online

Outputs:
  predictions/prediction_monitor_report.json
  predictions/reports/PREDICTION_MONITOR.md
  results/monitor/prediction_monitor_report.json
  results/monitor/PREDICTION_MONITOR.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from prediction_paths import newest_prereg_freeze_path  # noqa: E402

REGISTRY = ROOT / "predictions" / "prediction_monitor_registry.yaml"
PREREG = ROOT / "predictions" / "preregistered_predictions_manifest.yaml"
FREEZE = newest_prereg_freeze_path()
MARGIN = ROOT / "data" / "benchmark_margin_audit.json"
CONTESTED = ROOT / "data" / "contested_observables_closure.json"
FUTURE = ROOT / "predictions" / "contested_future_observation_ledger.json"
DOMAIN_ATLAS = ROOT / "predictions" / "domain_prediction_atlas.json"
H0_MULTI = ROOT / "predictions" / "h0_multi_tool_predictions.json"
H0_SIGHT = ROOT / "predictions" / "h0_sightline_predictions.json"
OUT_JSON = ROOT / "predictions" / "prediction_monitor_report.json"
OUT_MD = ROOT / "predictions" / "reports" / "PREDICTION_MONITOR.md"
RESULTS_JSON = ROOT / "results" / "monitor" / "prediction_monitor_report.json"
RESULTS_MD = ROOT / "results" / "monitor" / "PREDICTION_MONITOR.md"

GREEN_CEILING = 0.5


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _load_yaml(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        import yaml

        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _margin_index(margin: dict) -> dict[str, dict]:
    idx: dict[str, dict] = {}
    for row in margin.get("all_domains") or []:
        dom = str(row.get("domain") or "")
        f = str(row.get("file") or "")
        if dom:
            idx[dom.lower()] = row
            idx[dom] = row
        if f:
            stem = Path(f).stem.replace("_benchmark", "")
            idx[stem.lower()] = row
            idx[f.lower()] = row
    return idx


def _find_panel(idx: dict[str, dict], hint: str | None) -> dict | None:
    if not hint:
        return None
    keys = [
        hint,
        hint.lower(),
        hint.replace("_", " "),
        hint.replace("-", "_"),
    ]
    for k in keys:
        if k in idx:
            return idx[k]
        for ik, row in idx.items():
            if hint.lower() in str(ik).lower():
                return row
    return None


def _panel_status(row: dict | None) -> dict[str, Any]:
    if not row:
        return {
            "status": "no_local_panel",
            "pooled_median_error_pct": None,
            "green_gate_pass": None,
        }
    med = row.get("official_pooled_median_error_pct")
    if med is None:
        med = row.get("pooled_median_error_pct")
    green = row.get("green_gate_pass")
    if green is None and med is not None:
        green = float(med) <= GREEN_CEILING
    st = "green_hold" if green else "gate_fail"
    if med is not None and float(med) > GREEN_CEILING * 0.7 and green:
        st = "green_watch"  # approaching ceiling
    return {
        "status": st,
        "pooled_median_error_pct": med,
        "green_gate_pass": green,
        "domain": row.get("domain"),
        "file": row.get("file"),
    }


def _probe_gwosc() -> dict[str, Any]:
    """Lightweight public GWOSC catalog count (optional online)."""
    url = "https://www.gwosc.org/eventapi/json/GWTC/"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "FSOT-prediction-monitor/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        events = data.get("events") or {}
        n = len(events) if isinstance(events, dict) else int(data.get("numRows") or 0)
        return {"ok": True, "event_count": n, "source": url}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as e:
        return {"ok": False, "error": str(e), "source": url}


def _probe_http_head(url: str) -> dict[str, Any]:
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "FSOT-prediction-monitor/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return {"ok": True, "status": getattr(resp, "status", None), "url": url}
    except Exception as e:
        # Some endpoints reject HEAD; try GET range
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "FSOT-prediction-monitor/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                return {"ok": True, "status": getattr(resp, "status", None), "url": url}
        except Exception as e2:
            return {"ok": False, "error": f"{e}; {e2}", "url": url}


def evaluate_watch(
    watch: dict,
    *,
    margin_idx: dict[str, dict],
    freeze: dict,
    contested: dict,
    online: bool,
) -> dict[str, Any]:
    check = watch.get("check") or {}
    kind = check.get("kind") or "manual_or_catalog"
    out: dict[str, Any] = {
        "id": watch.get("id"),
        "title": watch.get("title"),
        "sector": watch.get("sector"),
        "pred_ids": watch.get("pred_ids") or [],
        "fsot_lock": watch.get("fsot_lock"),
        "unit": watch.get("unit"),
        "kill_if": watch.get("kill_if"),
        "urgency": watch.get("urgency"),
        "data_drop": watch.get("data_drop") or {},
        "check_kind": kind,
        "outcome": "open_predata",
        "detail": {},
    }

    # Contested observables with same name/property
    for ob in contested.get("observables") or []:
        name = str(ob.get("name") or "")
        if any(
            str(pid).replace("PRED-", "").lower() in name.lower()
            for pid in (watch.get("pred_ids") or [])
        ) or (
            watch.get("fsot_lock") is not None
            and ob.get("measured") is not None
            and abs(float(ob.get("measured")) - float(watch["fsot_lock"]))
            / max(abs(float(watch["fsot_lock"])), 1e-12)
            < 0.05
        ):
            out["detail"]["contested_match"] = {
                "name": name,
                "fsot_error_pct": ob.get("fsot_error_pct"),
                "within_green_gate": ob.get("within_green_gate"),
                "status": ob.get("status"),
            }

    if kind == "open_science_panel":
        row = _find_panel(margin_idx, check.get("panel_hint"))
        ps = _panel_status(row)
        out["detail"]["panel"] = ps
        if ps.get("green_gate_pass") is True:
            out["outcome"] = "local_green_hold"
        elif ps.get("green_gate_pass") is False:
            out["outcome"] = "local_gate_fail"
        else:
            out["outcome"] = "open_predata"

    elif kind == "open_api" and online:
        probe = check.get("open_probe")
        if probe == "gwosc_event_count":
            g = _probe_gwosc()
            out["detail"]["online_probe"] = g
            if g.get("ok"):
                out["outcome"] = "data_available"
                out["detail"]["note"] = (
                    f"GWOSC GWTC reports {g.get('event_count')} events — "
                    "compare residual panels; do not retune freeze."
                )
            else:
                out["outcome"] = "probe_failed"
        else:
            out["outcome"] = "open_predata"

    elif kind == "literature_watch":
        out["outcome"] = "open_predata"
        out["detail"]["note"] = "Literature kill-check; no auto scrape of papers."

    else:
        # manual / catalog — optional URL liveness when online
        urls = (watch.get("data_drop") or {}).get("urls") or []
        if online and urls:
            out["detail"]["url_probes"] = [_probe_http_head(u) for u in urls[:3]]
            if any(p.get("ok") for p in out["detail"]["url_probes"]):
                out["outcome"] = "source_reachable_awaiting_release"
            else:
                out["outcome"] = "open_predata"
        else:
            out["outcome"] = "open_predata"

    # Freeze cross-link
    freeze_ids = {p.get("id") for p in (freeze.get("sector_predictions") or [])}
    out["detail"]["in_t5_freeze"] = bool(set(watch.get("pred_ids") or []) & freeze_ids)

    return out


def build_report(*, online: bool) -> dict:
    reg = _load_yaml(REGISTRY)
    prereg = _load_yaml(PREREG)
    freeze = _load_json(FREEZE)
    margin = _load_json(MARGIN)
    contested = _load_json(CONTESTED)
    future = _load_json(FUTURE)
    atlas = _load_json(DOMAIN_ATLAS)
    h0_multi = _load_json(H0_MULTI)
    h0_sight = _load_json(H0_SIGHT)
    margin_idx = _margin_index(margin)

    watches = reg.get("watches") or []
    results = [
        evaluate_watch(w, margin_idx=margin_idx, freeze=freeze, contested=contested, online=online)
        for w in watches
    ]

    counts: dict[str, int] = {}
    for r in results:
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1

    prereg_preds = prereg.get("predictions") or []
    with_future = sum(1 for p in prereg_preds if p.get("future_survey"))
    domains = sorted({p.get("domain") for p in prereg_preds if p.get("domain")})
    atlas_sum = atlas.get("summary") or {}
    atlas_preds = atlas.get("predictions") or []
    residual_holds = [p for p in atlas_preds if p.get("kind") == "residual_hold"]
    residual_fail = 0
    for p in residual_holds:
        dname = str(p.get("domain") or "")
        row = margin_idx.get(dname) or margin_idx.get(dname.lower())
        if row is not None and row.get("green_gate_pass") is False:
            residual_fail += 1

    report = {
        "generated_at": _now(),
        "online": online,
        "authority_pin_prefix": "D1D38A",
        "registry_version": reg.get("version"),
        "schedule": reg.get("schedule"),
        "summary": {
            "watch_count": len(results),
            "outcomes": counts,
            "prereg_prediction_count": len(prereg_preds),
            "prereg_with_future_survey_tag": with_future,
            "prereg_domain_count": len(domains),
            "atlas_prediction_count": atlas_sum.get("prediction_count") or len(atlas_preds),
            "atlas_domains_covered": atlas_sum.get("green_domains_covered"),
            "atlas_by_kind": atlas_sum.get("by_kind"),
            "h0_multi_tool_count": h0_multi.get("tool_count")
            or atlas_sum.get("h0_multi_tool_count"),
            "h0_fsot_span": (h0_multi.get("span_km_s_mpc") or {}),
            "h0_sightline_host_count": h0_sight.get("host_count")
            or atlas_sum.get("h0_sightline_host_count"),
            "h0_sightline_mean": h0_sight.get("host_mean_fsot_h0"),
            "h0_sightline_span": (h0_sight.get("span_km_s_mpc") or {}),
            "atlas_by_sector": atlas_sum.get("by_sector"),
            "non_cosmology_domains": atlas_sum.get("non_cosmology_domains"),
            "sector_portfolio_count": atlas_sum.get("sector_portfolio_count"),
            "residual_hold_gate_fails": residual_fail,
            "t5_freeze_id": freeze.get("freeze_id"),
            "t5_bundle_sha256": freeze.get("bundle_sha256"),
            "future_ledger_rows": len(future.get("future_observations") or []),
            "green_gate_pass_count": margin.get("green_gate_pass_count"),
            "green_gate_fail_count": margin.get("green_gate_fail_count"),
        },
        "watches": results,
        "h0_multi_tool_preview": (h0_multi.get("tools") or [])[:8],
        "h0_sightline_preview": (h0_sight.get("hosts") or [])[:8],
        "high_urgency_open": [
            r["id"]
            for r in results
            if r.get("urgency") == "high"
            and r.get("outcome")
            in {
                "open_predata",
                "source_reachable_awaiting_release",
                "data_available",
            }
        ],
        "commands": {
            "offline": "python scripts/run_prediction_monitor.py",
            "online": "python scripts/run_prediction_monitor.py --online",
            "rebuild_h0": "python scripts/build_h0_multi_tool_predictions.py",
            "rebuild_h0_sightline": "python scripts/build_h0_sightline_predictions.py",
            "rebuild_atlas": "python scripts/build_domain_prediction_atlas.py",
            "freeze": "python -c \"import sys; sys.path.insert(0,'scripts'); from build_toe_gap_closure import freeze_prereg; freeze_prereg()\"",
            "kaggle_pack": "python scripts/build_kaggle_prediction_pack.py",
        },
    }
    body = json.dumps({k: v for k, v in report.items() if k != "report_sha256"}, sort_keys=True, allow_nan=False).encode()
    report["report_sha256"] = hashlib.sha256(body).hexdigest()
    return report


def write_md(report: dict) -> None:
    s = report.get("summary") or {}
    lines = [
        "# FSOT Prediction Monitor",
        "",
        f"*Generated {report.get('generated_at')} · online={report.get('online')} · pin D1D38A*",
        "",
        "Tracks **preregistered** FSOT locks against near/future public data drops. "
        "Predicted centrals are frozen; this report only updates **outcome status**.",
        "",
        "## Summary",
        "",
        f"| Metric | Value |",
        f"|--------|------:|",
        f"| Watches | {s.get('watch_count')} |",
        f"| Prereg PREDs (hand YAML) | {s.get('prereg_prediction_count')} |",
        f"| **Atlas predictions** | **{s.get('atlas_prediction_count')}** |",
        f"| Atlas domains covered | {s.get('atlas_domains_covered')} |",
        f"| Multi-tool H₀ locks | {s.get('h0_multi_tool_count')} |",
        f"| Sightline host H₀ | {s.get('h0_sightline_host_count')} (mean {s.get('h0_sightline_mean')}) |",
        f"| H₀ tool span | {(s.get('h0_fsot_span') or {}).get('min_fsot')}–{(s.get('h0_fsot_span') or {}).get('max_fsot')} |",
        f"| Non-cosmology domains | {s.get('non_cosmology_domains')} |",
        f"| Sector portfolios | {s.get('sector_portfolio_count')} |",
        f"| Residual-hold gate fails | {s.get('residual_hold_gate_fails')} |",
        f"| PREDs with future_survey tag | {s.get('prereg_with_future_survey_tag')} |",
        f"| T5 freeze | `{s.get('t5_freeze_id')}` |",
        f"| Green gate | {s.get('green_gate_pass_count')}/{int(s.get('green_gate_pass_count') or 0) + int(s.get('green_gate_fail_count') or 0)} |",
        f"| Report SHA | `{report.get('report_sha256', '')[:16]}…` |",
        "",
        "Atlas kinds: " + ", ".join(f"{k}={v}" for k, v in sorted((s.get('atlas_by_kind') or {}).items())),
        "",
        "### Outcomes",
        "",
        "| Outcome | Count |",
        "|---------|------:|",
    ]
    for k, v in sorted((s.get("outcomes") or {}).items()):
        lines.append(f"| {k} | {v} |")

    lines.extend(
        [
            "",
            "## Multi-tool H₀ (bubble bleed)",
            "",
            "Full table: `predictions/reports/H0_MULTI_TOOL_PREDICTIONS.md`  ",
            "Theory: each measurement system samples a different BH→WH information-flow sector.",
            "",
            "| Tool | FSOT H₀ | Literature | Class |",
            "|------|--------:|-----------:|-------|",
        ]
    )
    for t in report.get("h0_multi_tool_preview") or []:
        lines.append(
            f"| {t.get('name')} | **{t.get('fsot_predicted_h0')}** | "
            f"{t.get('literature_anchor_h0')} | {t.get('tool_class')} |"
        )
    lines.extend(
        [
            "",
            "### Sightline hosts (sample)",
            "",
            "| Host | FSOT H₀ | Sector | Method |",
            "|------|--------:|--------|--------|",
        ]
    )
    for h in report.get("h0_sightline_preview") or []:
        lines.append(
            f"| {h.get('host')} | **{h.get('fsot_predicted_h0')}** | "
            f"`{h.get('sky_sector')}` | {h.get('method')} |"
        )
    lines.extend(
        [
            "",
            "Full hosts: `predictions/reports/H0_SIGHTLINE_PREDICTIONS.md`",
            "",
            "## High-urgency open watches",
            "",
        ]
    )
    hu = report.get("high_urgency_open") or []
    if not hu:
        lines.append("_None (or all closed)._")
    else:
        for wid in hu:
            lines.append(f"- `{wid}`")

    lines.extend(
        [
            "",
            "## All watches",
            "",
            "| ID | Sector | Urgency | Outcome | FSOT lock | Window |",
            "|----|--------|---------|---------|-----------|--------|",
        ]
    )
    for w in report.get("watches") or []:
        dd = w.get("data_drop") or {}
        lock = w.get("fsot_lock")
        lock_s = f"`{lock}`" if lock is not None else "—"
        lines.append(
            f"| {w.get('id')} | {w.get('sector')} | {w.get('urgency')} | "
            f"**{w.get('outcome')}** | {lock_s} | {dd.get('window', '')} |"
        )

    lines.extend(
        [
            "",
            "## Schedule",
            "",
            "```text",
            (report.get("schedule") or {}).get("recommended_interval", "7d"),
            "  python scripts/run_prediction_monitor.py",
            (report.get("schedule") or {}).get("online_interval", "14d"),
            "  python scripts/run_prediction_monitor.py --online",
            "```",
            "",
            "Related: `predictions/prediction_monitor_registry.yaml` · `docs/PREDATA_RISK.md` · "
            "`predictions/toe_prereg_freeze.json` · `docs/INDEPENDENT_REPRODUCTION.md` · "
            "`results/INDEX.md` (outcomes, not predictions)",
            "",
        ]
    )
    text = "\n".join(lines).rstrip() + "\n"
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text(text, encoding="utf-8")
    RESULTS_MD.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_MD.write_text(text, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="FSOT prediction monitor")
    ap.add_argument("--online", action="store_true", help="Probe public endpoints (GWOSC, URL heads)")
    ap.add_argument("--offline", action="store_true", help="Force offline (default)")
    args = ap.parse_args()
    online = bool(args.online) and not args.offline

    report = build_report(online=online)
    payload = json.dumps(report, indent=2, allow_nan=False)
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(payload, encoding="utf-8")
    RESULTS_JSON.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_JSON.write_text(payload, encoding="utf-8")
    write_md(report)

    s = report["summary"]
    print(f"Wrote {OUT_JSON}")
    print(f"Wrote {OUT_MD}")
    print(f"Wrote {RESULTS_JSON}")
    print(f"Wrote {RESULTS_MD}")
    print(
        f"  watches={s['watch_count']} outcomes={s['outcomes']} "
        f"preds={s['prereg_prediction_count']} future_tagged={s['prereg_with_future_survey_tag']} "
        f"online={online}"
    )
    fails = (s.get("outcomes") or {}).get("local_gate_fail", 0)
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
