# Learning in Public — draft post

A public post is a **required deliverable** for Homework 1. Tag
**DataTalksClub** and **Nebius**, and submit the post link with the form.

> ## ⚠️ Before posting
>
> The homework instructions explicitly forbid sharing **credentials, Endpoint
> tokens or bucket keys**. Your Endpoint URL and token are live secrets.
>
> - Check any screenshot for a visible URL, token, or `.env` contents.
> - Check that a terminal screenshot does not include the output of
>   `setup_endpoint()` or a browser address bar.
> - Attach the generated postcards, never the console.

All figures below come from the real run `runs/real/20261205T031503Z/`.
The post is ready to publish as written.

---

## Draft (LinkedIn / X)

> 🍁 **Autumn in Algonquin — ten postcards from one GPU run**
>
> Week 1 of the DataTalksClub *Production AI Agents for Generative Media*
> course, and the task was deceptively simple: generate ten media assets in a
> single run and work out what they actually cost.
>
> I generated ten photorealistic postcards of Algonquin Provincial Park at
> peak maple colour — Canoe Lake at dawn, Barron Canyon, Centennial Ridges —
> using **Sana** on a preemptible **L40S** Serverless Endpoint on **Nebius**.
>
> Three things I did not expect:
>
> 1️⃣ **A seed does not make a series consistent.** A seed buys
> reproducibility — same settings, same picture. It does nothing to keep ten
> *different* scenes looking related. What actually held the set together was
> an identical style anchor appended to every prompt, one shared negative
> prompt, and identical size/steps/guidance. Only the one-line scene
> description changed.
>
> 2️⃣ **Most of the cost is not generation.** Median generation time was
> **2.96 s** per image, but the run also paid for 177.6 s of provisioning and
> weight loading before the first request. At ten assets that fixed span
> dominates; at N = 1000 it amortises away to **$0.000653** per asset — a 58×
> drop in cost per asset from the *identical* run. Batch size is the lever,
> not generation speed.
>
> 3️⃣ **`RUNNING` does not mean ready.** The console says RUNNING as soon as
> the container starts, while the server is still pulling weights and
> returning 502s. My own pipeline recorded a model-load time of 0.615 s, which
> was nonsense — it had polled `/v1/models` 55.6 s *after* the server was
> already up, so it measured one HTTP round trip. I had to reconstruct the
> real fixed span from the server logs. Measure the thing you think you are
> measuring.
>
> And the rule I will not forget: **an Endpoint bills for every second it is
> RUNNING, idle or not.** I built and tested the entire pipeline offline
> against a simulated generator first, so the live Endpoint only had to be up
> long enough to load the model, make ten pictures, and be stopped. Even so,
> 21% of my billed window was idle time that bought nothing.
>
> 📊 Median generation time: **2.96 s**
> 📊 Projected cost per asset at N = 1000: **$0.000653**
> 📊 Breakeven vs a per-call API: **218 assets**
>
> *(Compute rate is provisional at $0.75/hour pending billing verification, so
> the cost figures are projections, not invoiced amounts.)*
>
> #DataTalksClub #Nebius #GenerativeAI #MLOps #Sana
>
> 🔗 https://github.com/VickyH-99/autumn-algonquin-ai-postcards

---

## Figures used, and where they come from

| Figure | Value | Source |
|---|---|---|
| Median generation time | 2.96 s | median of `latency_s` in `metrics.json` |
| Fixed span | 177.587 s | reconstructed from the Nebius server log |
| Cost per asset at N=1000 | $0.000653 | `cost-analysis.json` |
| Breakeven | 218 assets | vs fal.ai Sana, 0.786432 MP × $0.001/MP |
| Idle share of billed window | 21% | 55.609 s of 266.008 s |

> **The compute rate is provisional.** All cost figures assume **$0.75/hour**
> for a preemptible L40S, taken from the course cost table, with storage
> estimated separately at $0.06/hour. These are *projections from measured
> timings*, not invoiced amounts. Confirm against Billing → Usage before
> presenting them as actual cost.

## Suggested images

Attach 3–4 of the strongest postcards from `runs/real/20261205T031503Z/`, or
one of the contact sheets in `outputs/`. A tight set reads better than a
contact sheet of all ten.
