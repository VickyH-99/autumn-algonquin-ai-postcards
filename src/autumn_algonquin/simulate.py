"""Offline stand-in for the course's ImageGenerator — no GPU, no network, no cost.

Why this exists
---------------
Phase A must prove the whole pipeline works (prompt assembly, file naming,
metrics.json, the cost arithmetic) BEFORE any Nebius Endpoint is created,
because an Endpoint bills for every second it is RUNNING. Debugging on a live
Endpoint is debugging with the meter on.

Why not reuse ImageGenerator with a fake `pipe`?
------------------------------------------------
`ImageGenerator.__init__` accepts a `pipe` object, but any non-None `pipe`
routes `generate_image()` into the local-GPU branch, which does `import torch`
and calls `torch.cuda.*`. That branch cannot run on this laptop. So instead
this class *duck-types* the small part of the ImageGenerator interface that
`run_batch` actually uses:

    .model                 attribute
    .last_s                attribute, set after each call
    .generate_image(...)   returns the written Path

The real ImageGenerator is left completely untouched. run_batch accepts either
object, so the code path exercised offline is the same code path used for real.

SAFETY: every image produced here is stamped "SIMULATED" across the frame and
written only under runs/simulated/. These are placeholders, never homework
output.
"""
from __future__ import annotations

import random
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from models import SANA  # course helper

# Rough shape of a real Sana run on a preemptible L40S at 1024x768, 20 steps.
# These are PLAUSIBLE PLACEHOLDERS for exercising the arithmetic, not
# measurements. Phase B replaces them with real timings.
_SIM_FIRST_CALL_S = 5.4   # first call is slower: caches and kernels warm up
_SIM_TYPICAL_S = 3.1      # steady-state per image
_SIM_JITTER_S = 0.4

# Autumn palette, so the comparison sheet is readable while staying obviously fake.
_PALETTE = [
    ((176, 42, 34), (242, 169, 61)),
    ((138, 33, 48), (214, 138, 54)),
    ((191, 66, 31), (247, 201, 92)),
    ((122, 46, 40), (203, 120, 48)),
    ((163, 54, 36), (235, 183, 77)),
]


def _font(size: int):
    """A scalable default font, with a fallback for older Pillow builds."""
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1: load_default() takes no size
        return ImageFont.load_default()


def _placeholder_png(path: Path, width: int, height: int, caption: str, seed: int) -> None:
    """Draw a clearly-marked placeholder image."""
    top, bottom = _PALETTE[seed % len(_PALETTE)]
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)

    # Vertical gradient background.
    for y in range(height):
        t = y / max(1, height - 1)
        draw.line(
            [(0, y), (width, y)],
            fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)),
        )

    # Unmissable diagonal watermark.
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(overlay).text(
        (width // 2, height // 2),
        "SIMULATED",
        font=_font(max(28, width // 9)),
        fill=(255, 255, 255, 90),
        anchor="mm",
    )
    img = Image.alpha_composite(img.convert("RGBA"), overlay.rotate(18)).convert("RGB")

    # Footer band with the facts, so a stray file is always identifiable.
    draw = ImageDraw.Draw(img)
    draw.rectangle([(0, height - 74), (width, height)], fill=(18, 18, 18))
    draw.text((16, height - 64), "NOT A REAL GENERATION - offline placeholder",
              font=_font(17), fill=(255, 190, 190))
    draw.text((16, height - 40), caption[:110], font=_font(15), fill=(225, 225, 225))
    draw.text((16, height - 20), f"seed={seed}  {width}x{height}",
              font=_font(15), fill=(170, 170, 170))

    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, format="PNG")


class SimulatedImageGenerator:
    """Duck-typed stand-in for ImageGenerator. Writes placeholder PNGs locally."""

    #: run_batch reads this to label the run and refuse to mix outputs.
    simulated = True

    def __init__(self, model: str = SANA.model, *, sleep: bool = False, rng_seed: int = 0):
        self.model = model
        self.endpoint = None
        self.token = None
        self.last_s: float | None = None
        self.load_s: float | None = None
        self._calls = 0
        # `sleep=True` actually waits, for a realistic-feeling demo.
        # Default False so the offline test finishes instantly.
        self._sleep = sleep
        self._rng = random.Random(rng_seed)  # deterministic: same dry run twice

    def wait_ready(self) -> float:
        """Stand-in for common.wait_ready(): a plausible weight-load wait."""
        return 212.0  # ~3.5 min to pull and load ~9.7 GB of Sana weights

    def generate_image(
        self,
        prompt: str,
        *,
        out: str | Path = "runs/simulated/first-image.png",
        seed: int | None = SANA.seed,
        size: str = SANA.size,
        num_inference_steps: int = SANA.num_inference_steps,
        guidance_scale: float = SANA.guidance_scale,
        negative_prompt: str = SANA.negative_prompt,
        timeout: int = 300,
    ) -> Path:
        # Validate the size with the course's own parser, so an invalid size
        # fails offline exactly as it would against the real Endpoint.
        from image import _parse_size

        width, height = _parse_size(size)

        self._calls += 1
        base = _SIM_FIRST_CALL_S if self._calls == 1 else _SIM_TYPICAL_S
        latency = round(base + self._rng.uniform(-_SIM_JITTER_S, _SIM_JITTER_S), 3)
        if self._sleep:
            time.sleep(latency)
        self.last_s = latency

        path = Path(out)
        _placeholder_png(path, width, height, prompt, seed if seed is not None else 0)
        print(f"[SIMULATED] {path.name} in {latency:.1f} s (not a real generation)")
        return path.resolve()
