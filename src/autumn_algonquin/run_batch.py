"""Generate the ten Autumn-in-Algonquin postcards in ONE run, and measure it.

The homework requires one run containing one startup, one model load and ten
generations, then a fixed/marginal cost split and a projection to N = 1000.

This module is deliberately thin. Everything measurable is done by the course's
own helpers, imported from the cloned repo:

    common.setup_endpoint()   read BASE_URL / TOKEN from code/.env, prompt if absent
    common.wait_ready()       poll /v1/models until weights are actually loaded
    common.output_dir()       timestamped run directory, refuses to overwrite
    common.metrics()          the run-record skeleton (schema_version 1)
    common.asset_record()     per-file size + sha256
    common.write_json()       pretty JSON
    common.calculate_cost()   median latency, fixed/marginal split, breakeven
    image.ImageGenerator      POST /v1/images/generations

Two modes, kept strictly apart (see --dry-run):

    simulated -> runs/simulated/<timestamp>/   placeholder PNGs, fake timings
    endpoint  -> runs/real/<timestamp>/        real Sana output, real timings

Usage
-----
    # Phase A, offline, free:
    uv run python -m autumn_algonquin.run_batch --dry-run

    # Phase B, after credits arrive and an Endpoint is RUNNING (COSTS MONEY):
    uv run python -m autumn_algonquin.run_batch --endpoint --startup-s 95
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import common  # course helper

from . import prompts

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SIMULATED_ROOT = PROJECT_ROOT / "runs" / "simulated"
REAL_ROOT = PROJECT_ROOT / "runs" / "real"

#: Projection points. The homework asks specifically for N = 1000.
COUNTS = (1, 10, 100, 1000)


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def run(
    generator,
    *,
    mode: str,
    startup_s: float,
    ready_wait_s: float | None = None,
    api_price: float | None = None,
    run_dir: Path | None = None,
) -> Path:
    """Generate all ten postcards with `generator` and write the run record.

    `generator` is either image.ImageGenerator (real) or
    simulate.SimulatedImageGenerator (offline). Both expose .model, .last_s
    and .generate_image(), so this function never branches on which one it is.
    """
    is_sim = bool(getattr(generator, "simulated", False))

    # --- Requirement: simulated and real results must never be mixed. --------
    if is_sim and mode != "simulated":
        raise ValueError("A SimulatedImageGenerator may only write mode='simulated'")
    if not is_sim and mode == "simulated":
        raise ValueError("mode='simulated' requires SimulatedImageGenerator")

    root = SIMULATED_ROOT if mode == "simulated" else REAL_ROOT
    run_dir = common.output_dir(run_dir or (root / _timestamp()))

    if is_sim:
        # A tripwire in the directory itself, in case a file is ever copied out.
        (run_dir / "SIMULATED-DO-NOT-SUBMIT.txt").write_text(
            "Every PNG and every timing in this directory is a locally generated\n"
            "placeholder produced with no GPU and no API call. The numbers are\n"
            "plausible invented values used to test the pipeline offline.\n"
            "They are NOT measurements and must never be submitted as homework.\n"
            "Real results live in runs/real/.\n"
        )

    cfg = prompts.config()
    cfg["mode"] = mode
    cfg["simulated"] = is_sim
    metrics = common.metrics(cfg, mode)

    # --- Readiness: RUNNING != loaded. Sana pulls ~9.7 GB on first start. ----
    if is_sim:
        if ready_wait_s is None:
            ready_wait_s = generator.wait_ready()
    else:
        # Always poll, even when the caller supplied a ready_wait_s. Generating
        # against an Endpoint that is still loading weights just returns 502s,
        # so a supplied value may override the number RECORDED but never the
        # check itself. wait_ready() returns on the first poll if already ready.
        print("Waiting for the Endpoint to finish loading weights ...")
        started = time.perf_counter()
        common.wait_ready(generator.endpoint, generator.token)
        measured = time.perf_counter() - started
        ready_wait_s = measured if ready_wait_s is None else ready_wait_s
    metrics["startup_s"] = float(startup_s)
    metrics["ready_wait_s"] = float(ready_wait_s)
    metrics["load_s"] = None  # server-side for the Endpoint path; see ready_wait_s
    print(f"Ready. startup={startup_s:.1f}s  ready_wait={ready_wait_s:.1f}s")

    # --- The ten generations ------------------------------------------------
    cards = prompts.cards()
    gen_started = time.perf_counter()
    for card in cards:
        path = generator.generate_image(
            card["prompt"],
            out=run_dir / card["filename"],
            seed=card["seed"],
            size=prompts.POSTCARD.size,
            num_inference_steps=prompts.POSTCARD.num_inference_steps,
            guidance_scale=prompts.POSTCARD.guidance_scale,
            negative_prompt=prompts.NEGATIVE,
        )
        metrics["latency_s"].append(float(generator.last_s))
        record = common.asset_record(path)
        record.update(
            index=card["index"],
            slug=card["slug"],
            scene=card["scene"],
            seed=card["seed"],
            latency_s=float(generator.last_s),
        )
        metrics["assets"].append(record)
    gen_wall_s = time.perf_counter() - gen_started

    # --- Billing: an Endpoint bills the whole time it is RUNNING ------------
    if is_sim:
        gen_wall_s = sum(metrics["latency_s"])
        metrics["billing_basis"] = "simulated"
    else:
        metrics["billing_basis"] = "wall-clock: startup + ready_wait + generation"
    metrics["billable_s"] = float(startup_s) + float(ready_wait_s) + gen_wall_s
    metrics["status"] = "complete"

    # --- Cost: the course's own arithmetic ----------------------------------
    cost = common.calculate_cost(
        startup_s=float(startup_s),
        ready_s=float(ready_wait_s),
        latency_s=metrics["latency_s"],
        price_per_hour=prompts.COMPUTE_PRICE_PER_HOUR_USD,  # COMPUTE ONLY
        counts=COUNTS,
        api_price=api_price,
    )
    metrics["cost"] = cost
    metrics["cost"]["api_price_usd_per_image"] = api_price
    metrics["cost"]["counts"] = list(COUNTS)

    # Storage is attached to the Endpoint for its lifetime rather than consumed
    # per image, so it is reported separately and is NOT part of the marginal
    # cost per asset, the N projections, or the API breakeven.
    metrics["cost"]["compute_price_per_hour_usd"] = prompts.COMPUTE_PRICE_PER_HOUR_USD
    metrics["cost"]["storage_price_per_hour_usd"] = prompts.STORAGE_PRICE_PER_HOUR_USD
    metrics["cost"]["endpoint_quoted_price_per_hour_usd"] = (
        prompts.ENDPOINT_QUOTED_PRICE_PER_HOUR_USD
    )
    metrics["cost"]["storage_usd_for_run"] = (
        prompts.STORAGE_PRICE_PER_HOUR_USD / 3600.0 * metrics["billable_s"]
    )

    common.write_json(run_dir / "metrics.json", metrics)
    _print_summary(metrics, run_dir, is_sim)
    return run_dir


def _print_summary(metrics: dict, run_dir: Path, is_sim: bool) -> None:
    import statistics

    lat = metrics["latency_s"]
    cost = metrics["cost"]
    banner = "SIMULATED (not real measurements)" if is_sim else "REAL RUN"
    print("\n" + "=" * 68)
    print(f"  {banner}")
    print("=" * 68)
    print(f"  assets generated      : {len(metrics['assets'])}")
    print(f"  startup_s             : {metrics['startup_s']:.1f}")
    print(f"  ready_wait_s          : {metrics['ready_wait_s']:.1f}")
    print(f"  median latency (Q6)   : {statistics.median(lat):.2f} s")
    print(f"  mean latency          : {statistics.fmean(lat):.2f} s")
    print(f"  billable_s            : {metrics['billable_s']:.1f}")
    print(f"  compute $/hour        : ${prompts.COMPUTE_PRICE_PER_HOUR_USD:.2f}  "
          f"(preemptible L40S) <- drives the cost model")
    print(f"  storage $/hour        : ${prompts.STORAGE_PRICE_PER_HOUR_USD:.2f}  "
          f"(reported separately, excluded from per-asset cost)")
    print("-" * 68)
    print(f"  fixed cost per run    : ${cost['fixed_run_usd']:.4f}")
    print(f"  marginal cost / asset : ${cost['marginal_compute_usd']:.6f}  (compute)")
    print(f"  storage for this run  : ${cost['storage_usd_for_run']:.4f}  (separate line item)")
    for n in COUNTS:
        tag = "   <-- homework Q7" if n == 1000 else ""
        print(f"  cost/asset at N={n:<5}: ${cost['projected_compute_usd_per_asset'][str(n)]:.6f}{tag}")
    if cost["breakeven_assets"] is None:
        print("  breakeven vs API      : not computed (pass --api-price)")
    elif cost["breakeven_assets"] == 0:
        print("  breakeven vs API      : never - the API is cheaper than our marginal cost")
    else:
        print(f"  breakeven vs API      : {cost['breakeven_assets']} assets")
    print("=" * 68)
    print(f"  run directory: {run_dir}")
    if is_sim:
        print("  REMINDER: placeholders only. Nothing here is submittable.")
    print()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--dry-run",
        action="store_true",
        help="Phase A: offline placeholders, no GPU, no network, no cost.",
    )
    group.add_argument(
        "--endpoint",
        action="store_true",
        help="Phase B: generate against a live Nebius Endpoint. COSTS MONEY.",
    )
    parser.add_argument(
        "--startup-s",
        type=float,
        default=None,
        help="Seconds from clicking Create until the Endpoint reached RUNNING. "
             "Measure this with a stopwatch; it cannot be recovered afterwards.",
    )
    parser.add_argument(
        "--api-price",
        type=float,
        default=None,
        help="Comparison price in USD per image for a per-call API, used for the "
             "self-host breakeven. Cite your source in docs/homework-answers.md.",
    )
    parser.add_argument(
        "--sleep",
        action="store_true",
        help="--dry-run only: actually wait out the simulated latencies.",
    )
    args = parser.parse_args(argv)

    if args.dry_run:
        from .simulate import SimulatedImageGenerator

        print("Offline dry run: no GPU, no network, no charges.\n")
        generator = SimulatedImageGenerator(sleep=args.sleep)
        run(
            generator,
            mode="simulated",
            startup_s=args.startup_s if args.startup_s is not None else 95.0,
            api_price=args.api_price,
        )
        return 0

    # --- Phase B ------------------------------------------------------------
    if args.startup_s is None:
        parser.error(
            "--endpoint requires --startup-s: the measured seconds from Create "
            "to RUNNING. Without it the fixed cost per run is unknown."
        )
    from image import ImageGenerator

    print("LIVE RUN against a billed Endpoint. Stop the Endpoint when finished.\n")
    base, token = common.setup_endpoint()
    generator = ImageGenerator(base, token, prompts.POSTCARD.model)
    run(generator, mode="endpoint", startup_s=args.startup_s, api_price=args.api_price)
    print("Now STOP or DELETE the Endpoint in the Nebius console, then verify the status.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
