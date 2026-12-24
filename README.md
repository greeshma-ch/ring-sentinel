# Ring Sentinel

Detects coordinated abuse rings across Stripe payments and lets a human block them in Radar.

**Status:** runs end to end in a Stripe sandbox with one command (`docker compose up --build`). Independent project, not affiliated with or endorsed by Stripe. It is a streaming rewrite of an earlier, separate project (see "Lineage").

## Why this problem

A fraud ring is a graph problem hiding inside per-payment data. Radar scores payments one at a time, but abuse that is coordinated across accounts (many accounts sharing a device and an IP, for example) only becomes visible when you look across payments. I wanted to see whether that cross-payment view could be rebuilt on a real payments platform's own primitives and handed to a human reviewer, instead of staying a notebook exercise on a static dataset.

I already had a working ring-detection engine from an earlier project, which made this a concrete test: does the idea survive contact with a live event stream?

I inferred this gap from how Radar behaves publicly. **I have not validated it with real merchants**, and Radar may cover parts of it better than I assume.

## Lineage

This is a rewrite, not a continuation. The earlier project, [abuse-ring-sentinel](https://github.com/greeshma-ch/abuse-ring-sentinel), is a batch pipeline run from the terminal: classical graph analysis (connected components, density, centrality) on a Kaggle dataset, with an explanation layer and an audit file. It stays in its own repository, unchanged.

This project keeps the detection idea and rebuilds everything around it for a payments-API setting: signed-webhook ingestion, Kafka, an incremental graph, a review dashboard, and enforcement through Radar. While porting it I also removed the fraud-label term from the score (see Benchmark).

## What Stripe's developer platform made easier

Each of these I observed in the sandbox:

- **Signed webhooks with stable event IDs.** Forged requests are rejected by signature verification, and event IDs make deduplication and replay straightforward.
- **Metadata flows from the PaymentIntent to the charge.** Attaching device, IP and account at payment creation means those identifiers arrive on the `charge.succeeded` event with no extra lookup.
- **Fingerprint and Radar outcome on the same event.** The card fingerprint, `outcome.risk_score` and `risk_level` arrive with the charge.
- **Radar value lists with a REST API.** A detection becomes an action with one idempotent call, and the list is the enforcement surface.
- **Idempotency keys.** A retried approval cannot write the same item twice.
- **Sandbox plus the CLI.** `stripe listen` forwards real signed events to the app, so the whole loop could be tested safely end to end.

What was harder or limited:

- The CLI's built-in `payment_intent` trigger failed on the current API version, so the simulator creates real PaymentIntents instead.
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

## Kafka and Ruby at a glance

**Kafka is the backbone.** The webhook edge only has to get an event safely into the log. Everything else reads from it, so processing is decoupled from Stripe's retries and can be replayed.

| Topic | Key | What it holds | Retention |
|---|---|---|---|
| `events.raw` | Stripe event id | Verified Stripe events exactly as received | unlimited |
| `events.canonical` | account id | Normalized payment events | unlimited |
| `cluster.verdicts` | cluster id | Snapshot of each flagged group as it grows | default |
| `events.dlq` | event id | Events the engine could not parse or use | default |

All four topics have 3 partitions and replication factor 1. Two consumer groups read them: `sentinel-engine` (raw events to canonical events, verdicts and dead letters) and `sentinel-api` (verdicts into the review store). Producers are idempotent, and the engine commits offsets only after processing a message (at-least-once delivery), de-duplicating by event id in memory. Limits: one broker, no replication, engine state held in memory (rebuilt by replaying `events.raw`), no schema registry.

**Ruby is deliberately thin.** The Sinatra webhook edge verifies Stripe's signature (rejecting forged, unsigned, stale or malformed requests), publishes each event to `events.raw` with `acks=all` and an idempotent producer, and returns a 5xx when the publish fails so Stripe retries. Seven RSpec request specs cover those cases, and the event envelope is typed with Sorbet. The sandbox traffic simulator is Ruby too. Everything downstream of the log is Python, which is why Ruby is a small share of the code.

**Kafka snapshot: topics, message counts, consumer-group lag and a real event**

![Kafka snapshot: topics, message counts, consumer-group lag and a real event](docs/screenshots/10-kafka-snapshot.png)

**Ruby webhook specs passing**

![Ruby webhook specs passing](docs/screenshots/11-ruby-specs.png)

## Screenshots

**After approving a ring: one ring approved, one pending, with the audit-log line**

![approved](docs/screenshots/02-dashboard-approved.png)

**The shared IP added to the Radar list by the API**

![radar list](docs/screenshots/03-radar-list.png)

**Label-free benchmark on Kaggle Fraud_Data.csv**

![benchmark](docs/screenshots/06-benchmark.png)

**Why flagged panel, top: cited AI summary, how it was caught, score breakdown**

![evidence summary](docs/screenshots/08-evidence-summary.png)

**Why flagged panel, bottom: numbered facts, members, what approving changes**

![evidence facts](docs/screenshots/09-evidence-facts.png)

## Benchmark (Kaggle Fraud_Data.csv, 151,112 transactions, 9.365% fraud)

At risk threshold 60:

| Clusters | Transactions flagged | Precision | Recall | Lift |
|---|---|---|---|---|
| 759 | 8,358 | 91.3% | 53.9% | 9.8x |

### A leakage I found in my own earlier version

The score in my earlier, separate project ([abuse-ring-sentinel](https://github.com/greeshma-ch/abuse-ring-sentinel)) included a `fraud_rate` term computed from labels. Its threshold of 90 effectively required clusters to be at least ~87% fraud, so part of the reported lift was built in. I removed the label term and re-measured: lift stayed at **9.8x** (previously 9.9x), so the structural rule carries the signal.

### What the benchmark does and doesn't show

- Precision is nearly flat from threshold 40 to 90 (91.3% to 92.4%). The rule "3+ accounts sharing a device AND an IP" does the detecting, and the threshold mostly trades recall for review workload.
- Recall is 53.9%: about half of the fraud is not in rings, so this complements per-transaction scoring.
- This dataset has unusually strong device-sharing structure. It is a benchmark, not a production accuracy claim.
- A held-out time split has not been done yet.

Reproduce: place Kaggle's `Fraud_Data.csv` in `engine/data/` (not committed), then from `engine/`: `python -m benchmarks.label_free_baseline data/Fraud_Data.csv`.

## Run it with one command (Docker)

Prerequisites: Docker (with Compose v2), a Stripe sandbox, and Ruby 3.2+ only for the traffic simulator.

1. In the Stripe Dashboard (sandbox), create a Radar value list of type IP address with alias `sentinel_ips`, and a rule: `Block if :ip_address: in @sentinel_ips`.
2. Create `api/.env` (see `api/.env.example`) with your sandbox `STRIPE_SECRET_KEY` and `RADAR_IP_LIST_ID` (the `rsl_...` id of that list). This file is never baked into an image; it is passed to the containers at runtime. For AI summaries, also set `GEMINI_API_KEY` or `GROQ_API_KEY` (optional; without one, the Why flagged panel shows the cited template summary).
3. Start everything:

```bash
docker compose up --build
```

4. In another terminal, generate traffic (two simulated rings plus organic accounts):

```bash
cd api && bundle exec ruby ../sim/fire_payments.rb
```

5. Open http://127.0.0.1:8000. Within about 20 seconds the two rings appear. Approve one and check the IP in the Radar list.

| Service | What it does |
|---|---|
| `kafka`, `kafka-init` | Single-node Kafka (KRaft); creates the four topics, with unlimited retention on the raw and canonical topics so events can be replayed |
| `listener` | Stripe CLI container running `stripe listen`; writes its own signing secret to a shared volume |
| `api` | Ruby/Sinatra webhook endpoint; verifies signatures and publishes to `events.raw`; reads the signing secret from the shared volume at start |
| `engine` | Python consumer: canonicalizes events, updates the streaming graph, publishes cluster verdicts |
| `review` | FastAPI review API and dashboard on port 8000, SQLite store, Radar enforcement |

Reset to a clean slate: `docker compose down -v` (also deletes Kafka data and the dashboard database; the Radar list in Stripe is not touched).

### Issues I hit running it, and the fixes

| Symptom | Cause and fix |
|---|---|
| Listener logs `[403]` for every forwarded webhook, and the `api` log shows no `POST` lines | Sinatra's development-mode host check rejects the `Host: api:4567` header the listener sends from another container. Fix: allow the host name inside the app class, `set :host_authorization, permitted_hosts: [".localhost", "localhost", "127.0.0.1", "api"]`. Putting that line outside the class raises `NoMethodError`. |
| `engine` or `review` exits with `ModuleNotFoundError` (`confluent_kafka`, `uvicorn`) | `engine/requirements.txt` was incomplete. Regenerate it from a working virtualenv (run from inside `engine/`) and rebuild. |
| Webhooks start failing after the `listener` container restarts | `api` reads the listener's signing secret once at startup. Run `docker compose restart api`. |
| Approving a ring does nothing in Radar after you delete its IP from the list | Stripe saves the response to the first request for an idempotency key and replays it for at least 24 hours. My approval key was the same every time, so Stripe replayed an old "already exists" answer. Each approval now sends a fresh random key. |
| The AI summary keeps showing the template | A validator-rejected answer had been cached per cluster version, so the model was never called again. Only validated AI answers are cached now, and reopening the panel retries. |

## AI summaries and the evidence panel

Each flagged cluster has a **Why flagged** panel that slides open under its card. Everything a reviewer needs to check the call is computed deterministically, with no model involved: how the group was linked, an exact score breakdown (group size, link density and shared identifiers, adding up to the score), numbered facts F1 to F11 with how each is computed, a member table, and what approving will change in Radar.

On top of that, a model (Gemini or Groq, chosen by environment variables) writes a short summary. It sees only the numbered, anonymous facts, never account ids, IPs or emails, and must tag every sentence with the facts it used. The summary is shown only if every sentence cites known facts, every number matches a fact cited in the same sentence, and it contains no identifier, recommendation or accusation. Otherwise the panel shows a template summary that cites the same facts and says why the AI text was not used. Clicking a citation jumps to its fact. The model explains; it never decides or enforces.

What testing showed: two failure modes appeared with a real model. Its reasoning leaked into the answer, and in another run the answer was cut off at the token limit. The validator rejected both and the panel fell back to the template. I fixed them by hiding the model's reasoning, raising the token budget and dropping an unfinished last sentence.

Limits: the check cannot catch misleading wording that uses correct numbers, and I have not measured how often a model passes it. The score measures how large and tightly linked a group is; on the Kaggle benchmark a higher score did not mean noticeably higher precision.

## Testing

`cd engine && pytest` runs the unit tests, including:
- streaming clusters equal a brute-force oracle on random event streams, and are independent of arrival order
- the Stripe event adapter, duplicate and malformed event handling (dead-letter topic)
- enforcement result handling, no double-enforcement on a repeated approval, append-only audit

## What is and isn't built

Built: signed-webhook ingestion, Kafka pipeline, streaming detection, review dashboard, Radar list enforcement, audit log, Stripe-sandbox traffic simulator, one-command Docker stack.

Not built (roadmap): hosted deployment, Postgres (SQLite is used), card-testing circuit breaker, React dashboard, pinned dependency versions and CI.

## Limitations

- **Simulated data.** Rings in the sandbox come from my simulator (6- and 5-account rings plus organic accounts). Simulator results are a demo, not accuracy.
- **Radar can't see server-side IPs.** Radar learns a customer's IP from the browser (Stripe.js), so server-side sandbox payments never match an IP rule ("0 payments matched" in the screenshot). Blocking is only demonstrable through a real checkout page.
- **Shared IPs can be innocent** (offices, mobile networks). That is why a human approves every action.
- **Engine state is in memory.** A restart of the engine container loses the graph; recovery requires replaying `events.raw`. Event deduplication is also in memory.
- **The signing secret is read once.** If the listener container restarts, restart `api`.
- **Dependencies are unpinned** in `engine/requirements.txt`, so builds are not fully reproducible.
- **The dashboard has no authentication** and is meant for local use only.
- **Typing:** Sorbet covers the typed event envelope only; the Sinatra webhook app is untyped.

## Design notes: why Python and Ruby

The detection engine, benchmark and review API are Python: that is where the graph and data tooling lives, and the engine began as an earlier Python project. The webhook edge is Ruby (Sinatra, with a Sorbet-typed event envelope) because it is a thin, security-sensitive boundary where Stripe's first-party SDK fits well, and because I chose to align with the stack Stripe is publicly known to use. The cost is two runtimes and a more involved Docker build. The two sides share only a language-neutral contract (Kafka topics carrying JSON), so either could be replaced.

The webhook endpoint has request-level specs (valid signature, wrong secret, missing header, stale timestamp, malformed body, Kafka failure), but the Ruby side is still the part I am least experienced in and would most want reviewed.
