# LLM Router Eval

Support teams can spend extra compute on every ticket or risk routing a correction to the wrong queue. On 24 synthetic tickets, a rule that escalates corrections matched the larger local classifier on all 24 while using **37.5% fewer dense multiply-accumulates**. No provider invoice or general LLM quality was measured.

## Run the comparison

From the source checkout root with uv and Python 3.12, run the following command. The first run installs locked packages. Inference stays local and requires no key.

```sh
uv run --frozen python -m llm_router_eval.compare
```

Inspect `router.rows` for the selected model, predictions, correctness, each attempt's state, charged MACs, latency in nanoseconds and nullable USD cost. Try the two-message demo, then force the budget to run out.

```sh
uv run --frozen python -m llm_router_eval.compare --trace fixtures/native.json
uv run --frozen python -m llm_router_eval.compare --cap 52
uv run --frozen pytest -q tests/test_compare.py
```

The [native trace](fixtures/native.json) produces billing via bag (52 MACs), then access via position (208). Feed a synthetic JSON object containing up to 100 typed steps and 64 KiB. Message content is limited to 512 characters. Output uses a new local run ID and tool_call steps with costs and timings in `args`. Input text and arbitrary metadata stay out of output. A malformed message rejects the batch before dispatch.

## Paired evaluation

Python 3.12.10, NumPy 2.5.4, Windows, one sequential pass per strategy in table order. Each starts with 4,992 MACs. Exact queue match counts every [labelled ticket](fixtures/heldout.csv), including missing answers. Each latency column reports nearest-rank p95 over 12 requests in microseconds, including routing, reservations and inference, excluding training. With 12 observations this is the maximum. Cold starts and scheduling affect it substantially.

| Strategy | Easy | Correction | Overall | MACs | Easy p95 µs | Correction p95 µs |
|---|---:|---:|---:|---:|---:|---:|
| Bag only | 12/12 | 7/12 | 19/24 | 1,248 | 196.2 | 41.1 |
| Position only | 12/12 | 12/12 | 24/24 | 4,992 | 73.8 | 1,426.5 |
| Routed | 12/12 | 12/12 | 24/24 | 3,120 | 71.8 | 26.2 |

Routing recovered five correct decisions over bag alone at 1,872 extra MACs. It saved 1,872 MACs against position alone at equal accuracy. Zero unanswered requests, zero fallback attempts and zero cap breaches across 72 clean requests. The target was at most one additional error versus position, at least 25% less dense work and no breaches or unanswered requests.

The 52-MAC drill answered one ticket and left 23 unanswered, recording 46 denials and no breach. Two injected failures (timeout and invalid success string) recovered the correct queue on 2/2 easy requests. Each reserved 260 MACs including the failed attempt. Unknown text exhausted both attempts in a separate test. A successful fallback means a valid label, which can still be wrong.

## How the router works

[Comparison code](src/llm_router_eval/compare.py) fits two ridge classifiers on synthetic single keywords and corrections. Bag counts terms in 13 bins. Position uses four trailing token slots with 13 bins each. Each computes four scores. Dense work is derived from the executed matrix dimensions (13 × 4 or 52 × 4), excluding training, tokenization and orchestration. Hardware instruction counts, energy, host price and USD savings are unknown.

The existing tier policy maps the token “instead” to the larger model. Other requests start with bag. Each strategy has a fresh SQLite compute ledger that atomically reserves work before dispatch. A denial, invalid response or inference failure allows one alternate for routing only. No refunds on ambiguous failure. The run-local cap resets on restart. Keep durable monetary accounting separate for provider work.

Easy examples contain two related terms. Corrections use two terms from different queues with matching synonym indices, excluded from training in both directions. Tests check both feature spaces for overlap. Labels and difficulty never enter model selection. The controlled grammar strongly favors this rule. New vocabulary, longer commands and alternative correction phrases need a new frozen test set. These are small fitted classifiers, with no generative model or paid service involved.

## Operations

To extend the vocabulary, update the training groups, hold out new combinations and rerun the overlap and budget tests. For an invalid trace, fix the input and start a fresh run. After a cap denial, inspect the unserved rows before choosing another budget. For rollback, return to the previous installed release and use the original offline commands below. This comparison never opens an existing provider ledger.

The comparison reuses this project's MIT-licensed policy and ledger infrastructure. The seven original policies, ten authored controls and synthetic pricing are retained for regression testing only. Their reports are separate from the measurements above.

## Reproduce the separate authored controls

With Python 3.12 and uv, prepare the locked environment and inspect capabilities:

```sh
uv sync --frozen
uv run --frozen python -m llm_router_eval status
```

From the repository, run the committed authored task/vector inputs into a **new** output directory whose parent exists:

```sh
uv run --frozen python -m llm_router_eval eval --tasks fixtures/implementation-controls/tasks.json --vectors fixtures/implementation-controls/requests.json --out ../router-demo-normal-001
```

The output contains `accounting.sqlite3`, `report.json` and `report.md`. All seven policies run against one six-cell matrix per input. Eight deterministic cases are eligible; two rubric cases remain unscored. Reports distinguish the actual external charge of zero from invented source-cost controls. Those values are not real model prices or quality results.

Add `--plots` to the normal or demo command to export `quality-cost.png`, `quality-cost.svg` and `figure-data.json`. The combined figure pairs the same deterministic cost/quality population with a separate local-computation timing panel. Canonical 95% family intervals use 2,000 shared draws and require at least two families; real model quality and latency remain unmeasured. Unknown costs omit points while preserving their lower/unknown-upper values in the exact table. See [plotting and reproducibility](docs/plotting.md).

Reusing the same output path returns exit code 2 and a closed refusal, preserving the existing files. Input validation also refuses before output creation. No implicit dataset source, overwrite, payload archive, provider credentials or network is required.

## Error and demonstration paths

Use a different fresh output path for every command:

```sh
uv run --frozen python -m llm_router_eval demo --tasks fixtures/implementation-controls/tasks.json --vectors fixtures/implementation-controls/requests.json --out ../router-demo-malformed-001 --scenario malformed
uv run --frozen python -m llm_router_eval demo --tasks fixtures/implementation-controls/tasks.json --vectors fixtures/implementation-controls/requests.json --out ../router-demo-budget-001 --scenario budget
uv run --frozen python -m llm_router_eval demo --tasks fixtures/implementation-controls/tasks.json --vectors fixtures/implementation-controls/requests.json --out ../router-demo-unknown-001 --scenario unknown_cost
```

`malformed` decodes an authored invalid structured response through the actual local adapter, retains failed capture status and falls back to frontier fixtures without a hidden call. `budget` adds an actual ledger rejection using explicitly synthetic prices in simulation mode; it creates no paid provider Result. `unknown_cost` preserves null source-cost points and upper bounds, while actual external charge remains zero.

`code`, `cheap` and `escalation` name observations of the same complete authored matrix: bounded local code executes, cheap answers are selected, and unvalidated cascade checkers escalate. These are construction demonstrations, not separately sampled model experiments.

## Separately admitted recorded replay

The separate `replay` command connects the existing frozen-corpus, recorded-capture,
campaign-history and comparison ports. It makes no provider requests or dataset downloads.
It requires actual caller-owned inputs; the repository includes no real corpus, independent
labels, reviewed model recordings or authority for a heldout campaign.

```sh
uv run --frozen python -m llm_router_eval replay --dataset /private/corpus.json --replay /private/recorded-inputs.json --admission /trusted/replay-admission.json --admission-sha256 "$ADMISSION_SHA256" --split dev --out ../new-recorded-replay
```

Obtain the admission file and its expected digest from the trusted caller separately from
the dataset/capture bundle. A digest pins bytes; it does not prove source rights, human
identity or independent experiment authority. The command validates those supplied bindings,
the fixed 300-item corpus/split, source receipts and configuration seal before creating output.
Synthetic captures are refused on this path. Missing source observations retain their assigned
denominators; rubric scoring remains unvalidated. The reports label retained recorded-source
metadata separately from the current external charge of zero and local replay timing.

Output is a new directory containing accounting/campaign SQLite metadata and safe aggregate
JSON/Markdown. Existing or partial output is refused without overwriting it. This command has
no implicit resume/reset or raw-payload archive. Heldout replay additionally requires matching
independent seal, dev lock, source revision and once-only history admission. See
[the replay wire contract](docs/evaluation-contracts.md#explicit-recorded-replay-cli).

## Accounting, privacy and interpretation

The SQLite/Decimal ledger owns funding and durable accounting. Policies use fresh public contexts and reuse the declared observations. Canonical fixed-population comparison retains missing/stale cases and explicitly not-run methods. Private scoring labels/rubrics do not enter routing requests or safe reports. Frozen population bytes and method configuration identities are checked before execution.

Reports show assigned/eligible/unscored coverage, source status counts, collection completeness, separate collection and counterfactual consumption costs, exact cost-per-pass ratios and local lookup/policy timing counts with p50/p95. The deterministic cohort pairs accuracy and source consumption on the same eight eligible cases. Separate GSM8K, MMLU, code, exact and rubric aggregates report assigned/eligible/family counts without raw identifiers; absent kinds and an empty deterministic cohort remain explicit. Cohort source costs cover model observations only: code-only execution can consume zero model sources while host-resource cost remains unknown. Incomplete or unknown source cost has no invented total or upper bound. Zero passes leaves cost-per-pass undefined. Local fixture lookup timing is not model latency or TTFT; a new execution produces new timing input. Re-rendering the same retained report is byte deterministic.

Report-only references use the deterministic cohort and already retained observations. A fixed seed (`20261014`) and three declared code/cheap/frontier integer-weight rows (`1/1/1`, `1/2/1`, `1/1/2`) draw only from publicly eligible tiers. Every grid row is shown; none is selected as a tuned winner. The cheapest-passing oracle uses completed private scoring only in reporting. If no tier passes it selects the least-cost eligible tier and remains failed; missing observations or an unknown cost rank produce explicit unavailable cases in the assigned denominator. Reference costs are counterfactual model-source costs, with unknown host cost and unmeasured timing. These references are not runnable routing policies.

See [evaluation contracts](docs/evaluation-contracts.md), [provider contracts](docs/provider-contracts.md), [data contracts](docs/data-contracts.md), [routing](docs/routing-contracts.md) and [scoring](docs/scoring-contracts.md). Reusable modules are under `src/llm_router_eval/shared`; the canonical vendored statistics engine retains its licence and source provenance.

## Remaining work and verification

See [limitations](docs/LIMITATIONS.md) for the authored controls. The optional [native SDK producer](docs/native-sdk.md) has local mocked-wire controls; independently reviewed live integration, project account/pricing bounds, licensed corpus inputs, independent labels/calibration, controlled heldout evaluation and model-quality conclusions remain outstanding. Optional viewer and telemetry emitter are deferred. Independent finished-app review and release acceptance are separate from local checks.

```sh
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen pytest -m "not live"
```
