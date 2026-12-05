"""Reconcile the measured run against the Nebius server logs, and finalise costs.

WHY THIS EXISTS
---------------
`runs/real/<ts>/metrics.json` is raw experimental evidence and is never
modified. But two of the numbers it records are client-side observations that
do NOT mean what their names suggest:

  startup_s    = 146.5  s  -- a stopwatch reading taken by hand
  ready_wait_s = 0.615  s  -- NOT the model load time (see below)

`ready_wait_s` is the time `common.wait_ready()` spent polling. By the time the
script first polled `/v1/models` (22:15:04.833) the server had already reported
"Application startup complete" at 22:14:09.224 -- 55.6 s earlier. So the first
poll succeeded immediately and 0.615 s is simply one HTTP round trip. The real
model load was 49.244 s, and it had finished before the client ever asked.

The server log gives the true timeline, so the fixed cost is reconstructed from
it as ONE non-overlapping span: provisioning -> application startup complete.
That span already contains container start and the 49.2 s model load, so adding
`startup_s`, `ready_wait_s` or the reported load time on top would double-count.

This module writes `cost-analysis.json` NEXT TO the untouched `metrics.json`.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

import common  # course helper

from . import prompts

RUN = "20261205T031503Z"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
RUN_DIR = PROJECT_ROOT / "runs" / "real" / RUN

#: Nebius server log, local clock, seconds past the hour 22:00.
LOG = {
    "provisioning":        671.637,  # 22:11:11.637
    "container_starting":  792.578,  # 22:13:12.578
    "model_load_start":    799.980,  # 22:13:19.980
    "startup_complete":    849.224,  # 22:14:09.224  <- ready to serve
    "first_models_200":    904.833,  # 22:15:04.833  <- client finally connects
    "last_image_200":      937.645,  # 22:15:37.645
}

#: Consecutive, non-overlapping segments. They sum exactly to the total.
SEGMENTS = [
    ("provision + container start", "provisioning",       "container_starting", "fixed"),
    ("container -> load start",     "container_starting", "model_load_start",   "fixed"),
    ("model load (server: 49.2 s)", "model_load_start",   "startup_complete",   "fixed"),
    ("idle: ready but unused",      "startup_complete",   "first_models_200",   "idle"),
    ("generation (10 images)",      "first_models_200",   "last_image_200",     "generation"),
]


def timeline() -> dict:
    rows, totals = [], {"fixed": 0.0, "idle": 0.0, "generation": 0.0}
    for label, a, b, kind in SEGMENTS:
        dur = round(LOG[b] - LOG[a], 3)
        totals[kind] += dur
        rows.append({"segment": label, "seconds": dur, "kind": kind})
    totals = {k: round(v, 3) for k, v in totals.items()}
    total = round(LOG["last_image_200"] - LOG["provisioning"], 3)
    assert abs(sum(totals.values()) - total) < 1e-6, "segments must sum to the span"
    return {"segments": rows, "totals": totals, "observed_total_s": total}


def build(api_price: float | None = None) -> dict:
    raw = json.loads((RUN_DIR / "metrics.json").read_text())
    lat = raw["latency_s"]
    tl = timeline()
    fixed_s = tl["totals"]["fixed"]        # 177.587
    idle_s = tl["totals"]["idle"]          # 55.609
    gen_s = tl["totals"]["generation"]     # 32.812
    rate_c = prompts.COMPUTE_PRICE_PER_HOUR_USD / 3600.0
    rate_s = prompts.STORAGE_PRICE_PER_HOUR_USD / 3600.0
    if api_price is None:
        api_price = raw["cost"].get("api_price_usd_per_image")

    # --- (A) The homework cost model: projected COMPUTE, zero idle ----------
    # Course helper. startup_s carries the whole reconstructed fixed span;
    # ready_s=0 because that span already includes the model load.
    projected = common.calculate_cost(
        startup_s=fixed_s,
        ready_s=0.0,
        latency_s=lat,
        price_per_hour=prompts.COMPUTE_PRICE_PER_HOUR_USD,
        counts=(1, 10, 100, 1000),
        idle_s=0.0,
        api_price=api_price,
    )
    projected["api_price_usd_per_image"] = api_price

    # --- (B) ESTIMATED observed-run cost, including idle and storage --------
    # This is derived from the server-log window x provisional rates. It is an
    # ESTIMATE, not a billed figure: the real invoice depends on how Nebius
    # rounds and meters, on the post-run idle until Stop, and on the two failed
    # attempts. Only Billing -> Usage gives the actual charge.
    median = statistics.median(lat)
    gen_vs_median = round(gen_s - 10 * median, 3)  # warm-up excess + overhead
    actual = {
        "billed_window_s": tl["observed_total_s"],
        "compute_usd": tl["observed_total_s"] * rate_c,
        "storage_usd": tl["observed_total_s"] * rate_s,
        "idle_s": idle_s,
        "idle_compute_usd": idle_s * rate_c,
        "generation_overhead_vs_10x_median_s": gen_vs_median,
    }
    actual["total_usd"] = actual["compute_usd"] + actual["storage_usd"]
    actual["is_estimate"] = True
    actual["basis"] = (
        "server-log window x provisional rates; excludes post-run idle and "
        "the two failed attempts. Not a billed figure - see Billing -> Usage."
    )

    return {
        "schema_version": 1,
        "note": "Derived analysis. The raw evidence in metrics.json is unmodified.",
        "source_metrics": f"runs/real/{RUN}/metrics.json",
        "rates": {
            "compute_usd_per_hour": prompts.COMPUTE_PRICE_PER_HOUR_USD,
            "storage_usd_per_hour": prompts.STORAGE_PRICE_PER_HOUR_USD,
            "provisional": True,
            "verify_against": "Nebius Billing -> Usage",
        },
        "client_measurements_as_recorded": {
            "startup_s": raw["startup_s"],
            "ready_wait_s": raw["ready_wait_s"],
            "why_ready_wait_is_misleading": (
                "The server was ready at 22:14:09.224; the client first polled "
                "/v1/models at 22:15:04.833, 55.609 s later. wait_ready() therefore "
                "returned on its first poll. 0.615 s is one HTTP round trip, not the "
                "model load, which took 49.244 s and had already finished."
            ),
            "fixed_s_implied_by_client": round(raw["startup_s"] + raw["ready_wait_s"], 3),
            "fixed_s_from_server_log": fixed_s,
            "understated_by_s": round(fixed_s - (raw["startup_s"] + raw["ready_wait_s"]), 3),
        },
        "timeline_from_server_log": tl,
        "median_latency_s": median,
        "projected_compute_cost": projected,
        "estimated_observed_run_cost": actual,
        "excluded_from_the_model": {
            "idle_before_first_request_s": idle_s,
            "post_run_idle_until_stop_s": None,
            "failed_attempts": [
                {"run_dir": "runs/real/20261204T205751Z", "outcome":
                 "no metrics.json, no images - aborted during model load (HF_TOKEN)",
                 "billed_s": None},
                {"run_dir": "runs/real/20261204T210713Z", "outcome":
                 "no metrics.json, no images - aborted during model load (HF_TOKEN)",
                 "billed_s": None},
            ],
            "note": "null = not measurable from local evidence; read Billing -> Usage.",
        },
    }


def contact_sheets() -> list[Path]:
    """Composite the REAL postcards. Reads existing PNGs only; generates nothing."""
    import image  # course helper

    out_dir = PROJECT_ROOT / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    pngs = sorted(RUN_DIR.glob("postcard-*.png"))
    made = []
    for n, chunk in enumerate([pngs[:5], pngs[5:]], start=1):
        dest = out_dir / f"contact-sheet-{n}.jpg"
        dest.write_bytes(image.image_comparison(chunk, height=200))
        made.append(dest)
    return made


def main() -> int:
    analysis = build()
    dest = RUN_DIR / "cost-analysis.json"
    common.write_json(dest, analysis)

    tl = analysis["timeline_from_server_log"]
    p = analysis["projected_compute_cost"]
    a = analysis["estimated_observed_run_cost"]

    print("=" * 70)
    print("  TIMELINE FROM SERVER LOG (non-overlapping)")
    print("=" * 70)
    for row in tl["segments"]:
        print(f"  {row['segment']:<30} {row['seconds']:>9.3f} s   [{row['kind']}]")
    print(f"  {'-' * 30} {'-' * 9}")
    print(f"  {'FIXED (provision -> ready)':<30} {tl['totals']['fixed']:>9.3f} s")
    print(f"  {'IDLE':<30} {tl['totals']['idle']:>9.3f} s")
    print(f"  {'GENERATION':<30} {tl['totals']['generation']:>9.3f} s")
    print(f"  {'OBSERVED TOTAL':<30} {tl['observed_total_s']:>9.3f} s")

    print()
    print("=" * 70)
    print("  (A) HOMEWORK COST MODEL - projected COMPUTE only, zero idle")
    print("=" * 70)
    print(f"  fixed per run          : ${p['fixed_run_usd']:.6f}")
    print(f"  marginal per asset     : ${p['marginal_compute_usd']:.6f}")
    for n in (1, 10, 100, 1000):
        tag = "   <-- Q7" if n == 1000 else ""
        print(f"  cost/asset at N={n:<5}  : ${p['projected_compute_usd_per_asset'][str(n)]:.6f}{tag}")
    print(f"  breakeven vs API       : {p['breakeven_assets']} assets")

    print()
    print("=" * 70)
    print("  (B) ESTIMATED OBSERVED-RUN COST - not a billed figure")
    print("=" * 70)
    print(f"  observed window        : {a['billed_window_s']:.3f} s")
    print(f"  compute                : ${a['compute_usd']:.6f}")
    print(f"  storage                : ${a['storage_usd']:.6f}")
    print(f"  ESTIMATED TOTAL        : ${a['total_usd']:.6f}  (not the invoice)")
    print(f"  of which idle          : {a['idle_s']:.3f} s = ${a['idle_compute_usd']:.6f}")
    print(f"  gen - 10x median       : {a['generation_overhead_vs_10x_median_s']:.3f} s")
    print()
    print("  NOT included: post-run idle until Stop, and 2 failed attempts.")
    print("  Both are unmeasurable locally - read Billing -> Usage.")
    print()

    for s in contact_sheets():
        print(f"  contact sheet: {s}")
    print(f"  analysis     : {dest}")
    print("  metrics.json : UNMODIFIED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
