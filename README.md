# Ring Sentinel

Detects coordinated abuse rings across Stripe payments and lets a human block them in Radar.

**Status:** working end to end in a Stripe sandbox (see "What is and isn't built"). Independent project, not affiliated with or endorsed by Stripe. It is a streaming rewrite of an earlier, separate project (see "Lineage").

## Why this problem

A fraud ring is a graph problem hiding inside per-payment data. Radar scores payments one at a time, but abuse that is coordinated across accounts (many accounts sharing a device and an IP, for example) only becomes visible when you look across payments. I wanted to see whether that cross-payment view could be rebuilt on a real payments platform's own primitives and handed to a human reviewer, instead of staying a notebook exercise on a static dataset.

I already had a working ring-detection engine from an earlier project (below), which made this a concrete test: does the idea survive contact with a live event stream?

I inferred this gap from how Radar behaves publicly. **I have not validated it with real merchants**, and Radar may cover parts of it better than I assume.

## Lineage: a separate earlier project

This is a rewrite, not a continuation. The original, [abuse-ring-sentinel](https://github.com/greeshma-ch/abuse-ring-sentinel), was built for the **Razorpay Buildathon** (AI Risk Manager track, abuse-ring loss class). It is a batch pipeline run from the terminal: classical graph analysis (connected components, density, centrality) on a Kaggle dataset, with an explanation layer and an audit file. It stays in its own repository, unchanged.

This project keeps the detection idea and rebuilds everything around it for a payments-API setting: signed-webhook ingestion, Kafka, an incremental graph, a review dashboard, and enforcement through Radar. While porting it I also removed the fraud-label term from the score (see Benchmark).

## What Stripe's developer platform made easier

Each of these I observed in the sandbox:

- **Signed webhooks with stable event IDs.** Forged requests are rejected by signature verification, and event IDs make deduplication and replay straightforward.
- **Metadata flows from the PaymentIntent to the charge.** Attaching device, IP and account at payment creation means those identifiers arrive on the `charge.succeeded` event with no extra lookup.
- **Fingerprint and Radar outcome on the same event.** The card fingerprint, `outcome.risk_score` and `risk_level` arrive with the charge.
- **Radar value lists with a REST API.** A detection becomes an action with one idempotent call, and the list is the enforcement surface.
- **Idempotency keys.** A retried approval cannot write the same item twice.
- **Sandbox plus the CLI.** `stripe listen` forwards real signed events to localhost, so the whole loop could be tested safely end to end.

What was harder or limited:

- The CLI's built-in `payment_intent` trigger failed on the current API version, so the simulator creates real PaymentIntents instead.
- I lost time to signing-secret mismatches between the CLI and my app; `sim/dev_listen.sh` now copies the running listener's secret into `.env`.
- Radar learns IPs from the browser, so server-side sandbox payments never match an IP rule.
- Sandbox test cards share one fingerprint, so detection runs on device, IP and email.

## How it works

```
Stripe (sandbox) --webhook--> Ruby/Sinatra API (signature check)
   --> Kafka: events.raw
   --> Python engine: events.canonical | cluster.verdicts | events.dlq
   --> review API (FastAPI + SQLite) --> dashboard
   --> human approves --> IPs added to a Radar value list + append-only audit row
```

- **Detection:** accounts are linked when they share at least two of {device, IP, email}. Components are tracked incrementally with union-find, so each new payment updates clusters without a rebuild. Clusters of 3+ accounts are scored by size, density and shared-identifier strength.
- **Label-free score:** no fraud labels are read at detection time. Labels are used only afterwards, to evaluate.
- **Human in the loop:** nothing is blocked automatically. Approving a cluster writes its shared IPs to a Radar value list through the REST API (with idempotency keys). Failures leave the cluster pending and are logged.
- **Audit log:** append-only, enforced by database triggers that reject updates and deletes.

## Screenshots

| | |
|---|---|
| After approving a ring | ![approved](docs/screenshots/02-dashboard-approved.png) |
| IP added to the Radar list by the API | ![radar](docs/screenshots/03-radar-list.png) |
| Benchmark | ![benchmark](docs/screenshots/06-benchmark.png) |

## Benchmark (Kaggle Fraud_Data.csv, 151,112 transactions, 9.365% fraud)

At risk threshold 60:

| Clusters | Transactions flagged | Precision | Recall | Lift |
|---|---|---|---|---|
| 759 | 8,358 | 91.3% | 53.9% | 9.8x |

### A leakage I found in my own earlier version

The score in my earlier, separate project ([abuse-ring-sentinel](https://github.com/greeshma-ch/abuse-ring-sentinel), built for the Razorpay Buildathon) included a `fraud_rate` term computed from labels. Its threshold of 90 effectively required clusters to be at least ~87% fraud, so part of the reported lift was built in. I removed the label term and re-measured: lift stayed at **9.8x** (previously 9.9x), so the structural rule carries the signal.

### What the benchmark does and doesn't show

- Precision is nearly flat from threshold 40 to 90 (91.3% to 92.4%). The rule "3+ accounts sharing a device AND an IP" does the detecting, and the threshold mostly trades recall for review workload.
- Recall is 53.9%: about half of the fraud is not in rings, so this complements per-transaction scoring.
- This dataset has unusually strong device-sharing structure. It is a benchmark, not a production accuracy claim.
- A held-out time split has not been done yet.

## Testing

`cd engine && pytest` runs 19 tests, including:
- streaming clusters equal a brute-force oracle on 40 random streams, and are independent of arrival order
- the Stripe event adapter, duplicate and malformed event handling (dead-letter topic)
- enforcement: added / already-present / error handling, no double-enforcement, append-only audit

## What is and isn't built

Built: signed-webhook ingestion, Kafka pipeline, streaming detection, review dashboard, Radar list enforcement, audit log, Stripe-sandbox traffic simulator.

Not built (roadmap): LLM-written explanations with a faithfulness check, one-command `docker compose` demo, hosted deployment, Postgres (SQLite is used), card-testing circuit breaker, React dashboard.

## Limitations

- **Simulated data.** Rings in the sandbox come from my simulator (6- and 5-account rings plus organic accounts). Test cards share one fingerprint, so detection runs on device, IP and email. Simulator results are a demo, not accuracy.
- **Radar can't see server-side IPs.** Radar learns a customer's IP from the browser (Stripe.js), so server-side sandbox payments never match an IP rule ("0 payments matched" in the screenshot). Blocking is only demonstrable through a real checkout page.
- **Shared IPs can be innocent** (offices, mobile networks). That is why a human approves every action.
- **Engine state is in memory.** A restart loses the graph; recovery requires replaying `events.raw`. Event deduplication is also in memory.
- **The dashboard has no authentication** and is meant for local use only.
- **Typing:** Sorbet covers the typed event envelope only; the Sinatra webhook app is untyped.

## Run locally

Prerequisites: Docker, Ruby 3.2+, Python 3.12, the Stripe CLI logged in to a sandbox.

1. `cd infra && docker compose up -d`, wait ~20s, then create the topics `events.raw`, `events.canonical`, `cluster.verdicts`, `events.dlq` with `kafka-topics.sh`. Set `retention.ms=-1` on `events.raw` and `events.canonical` so replay survives.
2. Copy `api/.env.example` to `api/.env` and fill in `STRIPE_SECRET_KEY`. Create a Radar value list of type `ip_address` with alias `sentinel_ips`, add a rule `Block if :ip_address: in @sentinel_ips`, and set `RADAR_IP_LIST_ID`.
3. `cd api && bundle install && bundle exec puma -p 4567`
4. `sim/dev_listen.sh` (starts `stripe listen` and writes the session signing secret into `api/.env`), then restart puma.
5. `cd engine && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && python -m sentinel.consumer`
6. In another terminal: `python -m sentinel.run_api`, then open http://127.0.0.1:8000
7. `cd api && bundle exec ruby ../sim/fire_payments.rb` to generate traffic.

Benchmark: place Kaggle's `Fraud_Data.csv` in `engine/data/` (not committed) and run `python -m benchmarks.label_free_baseline data/Fraud_Data.csv`.
