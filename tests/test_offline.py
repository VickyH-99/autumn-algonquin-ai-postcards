"""Offline tests. No GPU, no network, no cost.

These exist so that the pipeline is proven BEFORE a billed Endpoint is
created. Run with:

    uv run --extra dev pytest -q
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path

import pytest

import autumn_algonquin  # noqa: F401  (side effect: course helpers on sys.path)
import common
from autumn_algonquin import prompts, run_batch
from autumn_algonquin.simulate import SimulatedImageGenerator


# ---------------------------------------------------------------------------
# The prompt set
# ---------------------------------------------------------------------------
def test_exactly_ten_cards():
    """The homework requires ten assets in one run."""
    assert len(prompts.cards()) == 10


def test_seeds_and_slugs_are_unique():
    cards = prompts.cards()
    assert len({c["seed"] for c in cards}) == 10
    assert len({c["slug"] for c in cards}) == 10
    assert len({c["filename"] for c in cards}) == 10


def test_every_prompt_carries_the_style_anchor():
    """The style anchor is the main consistency lever; it must not be dropped."""
    for card in prompts.cards():
        assert prompts.STYLE_ANCHOR in card["prompt"], card["slug"]


def test_scene_text_is_what_varies():
    """Only the scene differs between cards, so the series reads as one set."""
    for card in prompts.cards():
        assert card["prompt"] == f"{card['scene']}, {prompts.STYLE_ANCHOR}"


def test_negative_prompt_is_not_inside_the_positive_prompt():
    """A classic mistake: pasting the negative list into the prompt itself."""
    for card in prompts.cards():
        assert "watermark" not in card["prompt"]


def test_size_passes_the_courses_own_validator():
    """image._parse_size enforces multiples of 32 between 256 and 2048."""
    from image import _parse_size

    assert _parse_size(prompts.POSTCARD.size) == (1024, 768)


def test_model_and_revision_are_pinned():
    """Reproducibility requires a pinned model revision, not a floating tag."""
    cfg = prompts.config()
    assert cfg["model"] == "Efficient-Large-Model/Sana_1600M_1024px_diffusers"
    assert cfg["model_revision"] == "ac0da2ff55fbe434795be0dce883042e4d49e2fc"


# ---------------------------------------------------------------------------
# The cost arithmetic (the course's common.calculate_cost)
# ---------------------------------------------------------------------------
def test_cost_math_against_hand_calculation():
    startup, ready, price = 95.0, 212.0, 0.75
    latencies = [5.7, 3.3, 3.0, 2.9, 3.1, 3.0, 3.3, 2.9, 3.1, 3.2]
    api_price = 0.04

    got = common.calculate_cost(
        startup_s=startup,
        ready_s=ready,
        latency_s=latencies,
        price_per_hour=price,
        counts=(1, 10, 100, 1000),
        api_price=api_price,
    )

    rate = price / 3600.0
    expected_fixed = rate * (startup + ready)
    expected_marginal = rate * statistics.median(latencies)

    assert got["fixed_run_usd"] == pytest.approx(expected_fixed)
    assert got["marginal_compute_usd"] == pytest.approx(expected_marginal)
    assert got["projected_compute_usd_per_asset"]["1000"] == pytest.approx(
        expected_fixed / 1000 + expected_marginal
    )


def test_cost_uses_median_not_mean():
    """Homework Q6 asks for the median. The slow first call must not inflate it."""
    latencies = [60.0] + [3.0] * 9  # one pathological warm-up call
    got = common.calculate_cost(
        startup_s=10.0, ready_s=10.0, latency_s=latencies, price_per_hour=0.75
    )
    rate = 0.75 / 3600.0
    assert got["marginal_compute_usd"] == pytest.approx(rate * 3.0)
    assert got["marginal_compute_usd"] < rate * statistics.fmean(latencies)


def test_per_asset_cost_falls_as_n_grows():
    """Fixed cost amortises; this is the whole point of the N=1000 projection."""
    got = common.calculate_cost(
        startup_s=95.0, ready_s=212.0, latency_s=[3.0] * 10,
        price_per_hour=0.75, counts=(1, 10, 100, 1000),
    )
    per = got["projected_compute_usd_per_asset"]
    assert per["1"] > per["10"] > per["100"] > per["1000"]


def test_breakeven_is_zero_when_api_is_cheaper_than_marginal():
    """Guard against reporting a nonsensical negative breakeven."""
    got = common.calculate_cost(
        startup_s=100.0, ready_s=100.0, latency_s=[3600.0],
        price_per_hour=0.75, api_price=0.0001,
    )
    assert got["breakeven_assets"] == 0


# ---------------------------------------------------------------------------
# Simulated / real separation  (explicit project requirement)
# ---------------------------------------------------------------------------
def test_simulated_generator_cannot_write_to_the_real_run_tree():
    gen = SimulatedImageGenerator()
    with pytest.raises(ValueError, match="only write mode='simulated'"):
        run_batch.run(gen, mode="endpoint", startup_s=1.0)


def test_simulated_mode_rejects_a_non_simulated_generator():
    class NotSimulated:
        model = "x"
        last_s = 1.0
        endpoint = "https://example.invalid"
        token = "t"

    with pytest.raises(ValueError, match="requires SimulatedImageGenerator"):
        run_batch.run(NotSimulated(), mode="simulated", startup_s=1.0)


def test_simulated_run_is_labelled_everywhere(tmp_path: Path):
    run_dir = run_batch.run(
        SimulatedImageGenerator(),
        mode="simulated",
        startup_s=95.0,
        api_price=0.04,
        run_dir=tmp_path / "sim",
    )
    # 1. a warning file in the directory
    assert (run_dir / "SIMULATED-DO-NOT-SUBMIT.txt").is_file()
    # 2. the metrics record says so in two places
    metrics = json.loads((run_dir / "metrics.json").read_text())
    assert metrics["mode"] == "simulated"
    assert metrics["config"]["simulated"] is True
    assert metrics["billing_basis"] == "simulated"


# ---------------------------------------------------------------------------
# The run record
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def sim_run(tmp_path_factory) -> dict:
    run_dir = run_batch.run(
        SimulatedImageGenerator(),
        mode="simulated",
        startup_s=95.0,
        api_price=0.04,
        run_dir=tmp_path_factory.mktemp("run") / "r",
    )
    return {"dir": run_dir, "metrics": json.loads((run_dir / "metrics.json").read_text())}


def test_ten_pngs_are_written(sim_run):
    pngs = sorted(sim_run["dir"].glob("postcard-*.png"))
    assert len(pngs) == 10
    for p in pngs:
        assert p.stat().st_size > 0
        assert p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_metrics_has_every_field_the_homework_needs(sim_run):
    m = sim_run["metrics"]
    for key in ("schema_version", "mode", "startup_s", "ready_wait_s",
                "latency_s", "billable_s", "config", "assets", "status", "cost"):
        assert key in m, key
    assert m["status"] == "complete"
    assert len(m["latency_s"]) == 10
    assert len(m["assets"]) == 10
    assert m["cost"]["projected_compute_usd_per_asset"]["1000"] > 0


def test_each_asset_records_its_seed_and_checksum(sim_run):
    for asset, card in zip(sim_run["metrics"]["assets"], prompts.cards()):
        assert asset["seed"] == card["seed"]
        assert asset["file"] == card["filename"]
        assert len(asset["sha256"]) == 64
        assert asset["bytes"] > 0


def test_images_are_the_configured_size(sim_run):
    from PIL import Image

    for png in sim_run["dir"].glob("postcard-*.png"):
        assert Image.open(png).size == (1024, 768)


def test_dry_run_is_deterministic():
    """Two dry runs with the same rng seed give identical timings."""
    a = SimulatedImageGenerator(rng_seed=0)
    b = SimulatedImageGenerator(rng_seed=0)
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        lat_a, lat_b = [], []
        for i, gen, acc in ((1, a, lat_a), (2, b, lat_b)):
            for card in prompts.cards()[:3]:
                gen.generate_image(
                    card["prompt"],
                    out=out / f"{i}-{card['filename']}",
                    seed=card["seed"],
                    size=prompts.POSTCARD.size,
                )
                acc.append(gen.last_s)
    assert lat_a == lat_b


def test_output_dir_refuses_to_overwrite(tmp_path: Path):
    """common.output_dir uses exist_ok=False, so a run can never clobber another."""
    target = tmp_path / "run"
    common.output_dir(target)
    with pytest.raises(FileExistsError):
        common.output_dir(target)
