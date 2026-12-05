# Autumn in Algonquin — The Beauty of Canadian Maple Leaves

Ten consistent, photorealistic autumn postcards of Algonquin Provincial Park,
generated with **Sana** on a **Nebius serverless L40S endpoint** in a single
measured run — then costed properly.

![Postcards 1–5](outputs/contact-sheet-1.jpg)
![Postcards 6–10](outputs/contact-sheet-2.jpg)

> Homework 1 for the DataTalksClub course *Production AI Agents for Generative
> Media*, Module 1 — "Make it work".

---

## Results

| Measure | Value |
|---|---|
| Assets generated | 10, in one run |
| Model | `Efficient-Large-Model/Sana_1600M_1024px_diffusers` @ `ac0da2ff…` |
| Hardware | 1× L40S, preemptible, Nebius serverless endpoint |
| Frame | 1024 × 768, 20 steps, guidance 4.5 |
| **Median generation time** | **2.96 s** |
| **Projected cost / asset @ N=1000** | **$0.000653** |
| Breakeven vs. per-call API | 218 assets |

The run is reproducible: every seed, prompt and setting is recorded in
[`metrics.json`](runs/real/20261205T031503Z/metrics.json).

---

## The interesting part: the measurement was wrong

The pipeline recorded `ready_wait_s = 0.615 s` for model loading. That number
is meaningless, and taking it at face value would have understated the fixed
cost of every run by 21%.

The Nebius server log showed why:

```
22:14:09.224   Application startup complete   ← server ready
22:15:04.833   GET /v1/models 200             ← client first polls, 55.6 s later
```

`wait_ready()` succeeded on its **first** poll, so 0.615 s is one HTTP round
trip — not a model load. The real load took **49.2 s** and had already finished
before the client ever asked.

The hand-held `startup_s = 146.5 s` was also wrong in the other direction: the
stopwatch started after provisioning was underway and stopped at `RUNNING`,
which precedes readiness.

**Fix:** reconstruct the fixed span from the server log as one continuous,
non-overlapping interval — provisioning → ready to serve.

| Segment | Seconds | Kind |
|---|---:|---|
| provision + container start | 120.941 | fixed |
| container → load start | 7.402 | fixed |
| model load *(server reported 49.2 s)* | 49.244 | fixed |
| **fixed subtotal** | **177.587** | |
| idle — ready but unused | 55.609 | idle |
| generation, 10 images | 32.812 | generation |
| **observed total** | **266.008** | |

The segments sum exactly to `22:15:37.645 − 22:11:11.637`. The 177.587 s span
*already contains* the container start and the 49.2 s load, so adding
`startup_s`, `ready_wait_s` or the reported load time on top would
double-count. The client's implied figure (146.5 + 0.615 = 147.115 s)
understates it by **30.47 s**.

---

## Cost analysis

Two numbers that are easy to conflate are kept apart.

### A — The cost model: projected **compute**, zero idle

```
rate          = $0.75/h ÷ 3600        = $0.000208333 /s
fixed_run     = 177.587 s × rate      = $0.036997      once per run
marginal      =   2.957 s × rate      = $0.000616      per asset
cost_at_N     = fixed_run / N + marginal
```

| N | 1 | 10 | 100 | **1000** |
|---|---:|---:|---:|---:|
| $/asset | 0.037613 | 0.004316 | 0.000986 | **0.000653** |

At N=1 you pay 177.6 s of provisioning and weight loading for a single picture.
By N=1000 that has amortised to $0.000037 and you are paying almost purely for
generation — a **58× drop** in cost per asset from the *identical* run.

This is the whole economic story of serverless GPU inference: **the fixed span
dominates, so batch size is the lever, not generation speed.**

### B — Estimated observed-run cost (*not* the invoice)

| Item | Seconds | USD (estimated) |
|---|---:|---:|
| Compute | 266.008 | $0.055418 |
| Storage @ $0.06/h | 266.008 | $0.004433 |
| **Estimated total** | | **$0.059852** |
| *of which idle* | 55.609 | *$0.011585* |

Estimated compute exceeds the model's `fixed + 10 × marginal` ($0.043158) by
$0.012260, which decomposes exactly:

- **55.609 s idle** — the endpoint was ready and billing for 55.6 s before the
  client connected. **21% of the window bought nothing.**
- **3.239 s** — real generation window (32.812 s) minus 10 × median (29.573 s):
  the warm-up penalty on image #1 plus per-request overhead.

> This is an **estimate**, not a billed figure. It assumes a provisional
> $0.75/h compute + $0.06/h storage split and prices exactly the observed
> window. It excludes post-run idle until *Stop* and two failed attempts.
> Only the provider's billing page gives the actual charge.

**Storage is deliberately excluded from the per-asset model.** It is attached
to the endpoint for its lifetime, not consumed per image; folding it into a
marginal cost would overstate what an image costs and distort the breakeven.

---

## How ten images were kept consistent

The course material makes a point worth repeating: **a seed buys
reproducibility, not identity.** The same seed with a different prompt gives a
different picture, so seeds alone will never make ten images look like a set.

This is a *landscape* series, so there is no character identity to preserve
(that would need a reference image and an edit model). A landscape series needs
a stable photographic look, achieved by holding four things fixed and varying
only a one-line scene description:

1. **`STYLE_ANCHOR`** — identical style suffix on every prompt: camera, light,
   palette, framing. The main lever.
2. **`NEGATIVE`** — one identical negative prompt for all ten.
3. **`POSTCARD`** — identical size, steps, guidance.
4. **`SEEDS`** — one fixed, recorded seed per card (1001–1010).

See [`prompts.py`](src/autumn_algonquin/prompts.py). The contact sheets above
are the result: one golden-hour key light, one crimson-and-amber palette
against dark evergreen, one deep-focus framing — across ten different places.

---

## Architecture

```
autumn-algonquin/
├── src/autumn_algonquin/
│   ├── course.py       bridge: puts the upstream course helpers on sys.path
│   ├── prompts.py      10 scenes, style anchor, negative, pinned settings
│   ├── simulate.py     offline stand-in for the generator — no GPU, no cost
│   ├── run_batch.py    the single metered run → metrics.json
│   └── reconcile.py    server-log reconstruction → cost-analysis.json
├── notebooks/
│   └── 01_autumn_postcards.ipynb      executed, with outputs
├── runs/
│   └── real/20261205T031503Z/         ← the experiment
│       ├── metrics.json               raw evidence, never modified
│       ├── cost-analysis.json         derived analysis
│       └── postcard-01..10-*.png      the ten assets
├── outputs/                           contact sheets
├── docs/learning-in-public.md
└── tests/test_offline.py              20 offline tests
```

**Upstream code is reused, not reimplemented.** The course repo is cloned
beside this project and imported read-only — `common.setup_endpoint`,
`wait_ready`, `output_dir`, `metrics`, `asset_record`, `calculate_cost`,
`image.ImageGenerator`, `image.image_comparison`, `models.SANA`. Only the
prompts, orchestration, simulator and reconciliation are local.

**Dependencies are deliberately small.** No `torch` or `diffusers` — the model
runs on the provider's GPU, so the local environment is ~100 MB instead of
~8 GB. No `requests` either; the upstream helper uses stdlib `urllib`.

---

## Simulated vs. real — kept strictly apart

A simulation harness let the entire pipeline be built and tested before the
billing meter ever started.

| | `runs/simulated/` | `runs/real/` |
|---|---|---|
| Source | `SimulatedImageGenerator` | live endpoint |
| Images | watermarked **SIMULATED** placeholders | real Sana output |
| Timings | plausible invented values | measured |
| Committed | no — regenerable, no evidential value | **yes** |

Four mechanisms enforce the separation: separate directory trees; a `SIMULATED`
watermark burned into every placeholder; a `SIMULATED-DO-NOT-SUBMIT.txt` in
each simulated run; and `run_batch.run()` **raising** if a simulated generator
is ever pointed at the real tree. Two tests cover it.

This is the practice the project is really about: **an endpoint bills for every
second it is `RUNNING`, idle or not.** Debugging on a live endpoint is
debugging with the meter on, so nothing reached the endpoint that had not
already been proven offline.

---

## Troubleshooting: two failed runs

Two endpoint runs were started and abandoned before the successful one. Both
left empty directories — no metrics, no images.

**Cause.** Sana's weights are pulled from Hugging Face at container start.
Without a valid `HF_TOKEN` in the endpoint environment the download failed and
the model never loaded. The container still reached `RUNNING`, and the endpoint
kept billing while `/v1/models` stayed empty and generation returned
`502 failed to connect to local service`.

**Why it was hard to diagnose.** That is *exactly* what a healthy endpoint
looks like during its first few minutes. `RUNNING` + 502 is both the normal
loading state and the permanently-stuck state. Only the endpoint's own logs
distinguish them.

**Takeaway.** `RUNNING` means the container started — nothing more. Polling
`/v1/models` is the only honest readiness signal, and a readiness **deadline**
is what turns a silent billing leak into a loud failure.

---

## Reproducing

Requires [`uv`](https://docs.astral.sh/uv/) and Python 3.12 or 3.13.
Everything except the final step is free and runs with no GPU and no network.

### 1. Get both repositories, side by side

This project imports helper modules from the DataTalksClub course repository.
That repository is **not** vendored here, so clone it yourself. The two
directories must sit next to each other, exactly like this:

```
<your-workspace>/
├── course-repo/        ← the upstream course (read-only reference)
└── autumn-algonquin/   ← this repository
```

```bash
mkdir autumn-algonquin-workspace && cd autumn-algonquin-workspace

# upstream course code — MIT, © 2026 Nebius and DataTalks.Club
git clone https://github.com/DataTalksClub/production-ai-agents-for-media-generation.git course-repo

# this project
git clone https://github.com/VickyH-99/autumn-algonquin-ai-postcards.git autumn-algonquin
```

If you keep the course clone somewhere else, point to it instead:

```bash
export COURSE_REPO=/path/to/production-ai-agents-for-media-generation
```

`src/autumn_algonquin/course.py` resolves the location and raises a message
telling you exactly what to do if the helpers cannot be found.

### 2. Install

```bash
cd autumn-algonquin
uv sync --extra notebooks
```

`uv.toml` keeps the download cache beside the project and builds `.venv` from
an interpreter already on the machine, so no global Python is modified.

### 3. Run offline — free, no GPU, no network, no charges

```bash
uv run python -m autumn_algonquin.prompts             # print the 10 prompts
uv run python -m autumn_algonquin.run_batch --dry-run # whole pipeline, placeholders
uv run --extra dev pytest tests -q                    # 20 tests
uv run python -m autumn_algonquin.reconcile           # cost analysis from the real run
uv run jupyter lab                                    # open the notebook
```

`--dry-run` writes watermarked placeholders to `runs/simulated/` and a complete
`metrics.json`, exercising prompt assembly, file naming, the metrics schema and
the full cost chain without touching a GPU.

`reconcile` recomputes the published cost analysis from the committed
`runs/real/.../metrics.json`, so every number in this README is reproducible
offline.

### 4. Run live — this bills by the hour

> **An endpoint bills for compute and disk the entire time it is `RUNNING`,
> idle or not.** Build and test offline first.

1. Create a Sana endpoint on Nebius from the template at
   `https://console.nebius.com/serverless/endpoint/create?template=sana`
   (preemptible L40S, token auth). Provide a valid `HF_TOKEN` in the endpoint
   environment, or the weight download fails silently — see *Troubleshooting*.
2. **Copy the token from the form before clicking Create** — it is shown once.
3. **Note the wall-clock time at Create.** That is `startup_s`, and it cannot
   be recovered afterwards.
4. `cp .env.example .env` and fill in `BASE_URL` and `TOKEN`. Confirm
   `git status` does not list `.env`.
5. Smoke-test a single 512×512 image before the metered run.
6. ```bash
   uv run python -m autumn_algonquin.run_batch --endpoint --startup-s <s> --api-price <usd>
   ```
7. **Stop or delete the endpoint, then re-read the status to confirm.**
8. Check the billing page the next day.

The notebook's live cell is guarded by `RUN_PHASE_B = False`, so a "Run All"
cannot repeat a billed run.

---

## Security

`.env` holds a live credential and is gitignored. No token, endpoint URL,
virtual environment or cache is committed. The notebook's stored outputs are
scrubbed — the upstream helper prints the last four characters of the token by
design, and that fragment is redacted here.

## Licence and attribution

Original code in this repository is **MIT**, © 2026 Vicky Huang — see
[`LICENSE`](LICENSE).

Third-party terms are set out in [`NOTICE`](NOTICE), in summary:

| Component | Terms |
|---|---|
| [Upstream course code](https://github.com/DataTalksClub/production-ai-agents-for-media-generation) | MIT, © 2026 Nebius and DataTalks.Club. **Not redistributed here** — cloned separately, imported read-only. |
| [Sana](https://huggingface.co/Efficient-Large-Model/Sana_1600M_1024px_diffusers) | Apache-2.0. The model card adds the Gemma Terms of Use and Prohibited Use Policy for its Gemma-2-2B-IT text encoder, and states the model is *"intended for research purposes only"* — in its intended-use section, whose own list includes artistic and educational use. |
| Generated images | The model card says nothing about output ownership. Published here for education and portfolio use. No model weights are redistributed. |

Read `NOTICE` and the linked terms before any commercial use. Nothing here is
legal advice.

The images are machine-generated interpretations of real places in Algonquin
Provincial Park — not photographs, and not factual representations.
