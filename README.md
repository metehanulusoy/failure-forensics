# failure-forensics

> Observability + automatic root-cause analysis for multi-step AI pipelines. When the final output of a chain (e.g. intake → extraction → classification → summarization) goes wrong, this tool tells you **which step broke** — usually in seconds, not hours of log-spelunking.

[![Tests](https://github.com/metehanulusoy/failure-forensics/actions/workflows/test.yml/badge.svg)](https://github.com/metehanulusoy/failure-forensics/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)
[![Type checked: mypy](https://img.shields.io/badge/typed-mypy%20strict-blueviolet.svg)](https://mypy-lang.org/)

`failure-forensics` (CLI: `forensics`) wraps any multi-step AI pipeline with a tracing layer that captures **strict-typed** inputs, outputs, and confidence scores per step, then runs an LLM-as-judge over the trace to point at the first step that visibly broke. Human-flagged failures automatically become test cases in a self-growing eval set, so today's bug is tomorrow's regression check.

---

## Why this exists

Multi-step AI pipelines (RAG, document processing, agent tool-chains) fail in characteristic ways:

- A summary hallucinates, but the model that produced it was given garbage input by an earlier step.
- A classifier silently regressed and is now mis-labeling 8% of inputs — and the summarizer dutifully writes summaries based on the wrong label.
- An extraction step started returning empty fields after a prompt edit, but downstream steps don't crash; they just degrade.

Stack traces don't help because nothing crashes. Eyeballing logs takes an hour per incident. This tool turns that into a structured 30-second answer.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        Pipeline (decorated steps)                       │
│   intake ──► extraction ──► classification ──► summarization ──► out    │
│      ▲           ▲              ▲                  ▲                    │
│      │           │              │                  │                    │
│      └───────────┴──────────────┴──────────────────┘                    │
│                @traced("step")  →  SpanRecord (input, output, conf)     │
└──────────────────────────────────────┬──────────────────────────────────┘
                                       │
                                       ▼
                          ┌──────────────────────────┐
                          │     TraceRecorder         │
                          │   (one per pipeline run)  │
                          └────────┬─────────────────┘
                                   │ TraceRecord (versioned schema)
                                   ▼
              ┌────────────────────────────────────────────────────┐
              │  TraceStore (SQLite index + per-trace JSON files)  │
              └────────┬───────────────────────────┬───────────────┘
                       │                           │
                       ▼                           ▼
           ┌────────────────────────┐   ┌────────────────────────────┐
           │ Backward-trace Analyzer│   │ Feedback-to-Eval Loop      │
           │ (LLM-as-judge per span)│   │ Human flag → atomic write  │
           │ → RootCauseAnalysis    │   │ → EvalCase row + flagged   │
           └────────────────────────┘   └────────────────────────────┘
```

Five independently testable components:

1. **Strict Pydantic contracts between steps** — no untyped dicts. `IntakeOutput`, `ExtractionOutput`, `ClassificationOutput`, `SummarizationOutput` are the only currency. The trace layer relies on this to render meaningful side-by-side diffs.
2. **Decorator-based instrumentation** — one-liner per step:
   ```python
   @traced("classification")
   async def classify(intake_out, extraction, *, ctx: SpanContext, ...) -> ClassificationOutput:
       ctx.set_confidence(0.9)
       ...
   ```
   The wrapper captures inputs (Pydantic-serialized), outputs, duration, errors, custom attributes, and per-span confidence. Works on sync or async functions.
3. **Trace storage** — SQLite for a narrow queryable index (`trace_id`, status, flagged, started_at), plus one JSON file per trace on disk for the bulky payload. Schema is versioned (`schema_version: 1`) and backward-compatible.
4. **Backward-trace analyzer** — runs an LLM-as-judge over every span in parallel, then walks the spans in order to find the **first significant quality cliff**. Errors short-circuit (no judge call needed; a step that raised is the root cause). Returns a typed `RootCauseAnalysis` with a per-span `SpanCritique` list and a single `root_cause_span_id`.
5. **Feedback-to-eval loop** — `POST /v1/traces/{id}/flag` writes the `flagged=true` flag and, atomically in the same SQLite transaction, derives an `EvalCase` from the flagged trace. Failure of either step rolls the whole thing back.

---

## Quickstart

```bash
git clone https://github.com/metehanulusoy/failure-forensics
cd failure-forensics
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,ui]"

export FORENSICS_OPENAI_API_KEY="sk-..."

# 1. Run a single document end-to-end and persist the trace.
forensics run --document-id doc-1 --text "Hi, please refund the $120 charged on Tuesday."

# 2. Start the API.
forensics serve  # http://localhost:8090

# 3. Inspect traces visually (Streamlit).
streamlit run -m forensics.explorer

# 4. List recent traces from CLI.
forensics traces --limit 10
```

A single run gives you something like:

```
trace_id=4c80a2b... status=ok
spans=4 duration_ms=1842
summary: Alice was charged $120 on Tuesday and is requesting a refund.
```

Then `POST /v1/traces/{id}/analyze` returns:

```json
{
  "trace_id": "4c80a2b...",
  "judge_model": "gpt-4o",
  "critiques": [
    {"span_id": "...", "name": "intake",         "quality": 1.0,  "is_root_cause_candidate": false},
    {"span_id": "...", "name": "extraction",     "quality": 0.42, "is_root_cause_candidate": true,
     "reason": "fields are empty; the doc clearly mentions a $120 charge"},
    {"span_id": "...", "name": "classification", "quality": 0.30, "is_root_cause_candidate": false},
    {"span_id": "...", "name": "summarization",  "quality": 0.50, "is_root_cause_candidate": false}
  ],
  "root_cause_span_id": "...",  // the extraction span
  "root_cause_explanation": "step 'extraction' was marked as root-cause candidate: fields are empty; ..."
}
```

---

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/runs` | Run the pipeline on a document; persist the trace. |
| `GET` | `/v1/traces?limit&only_flagged` | List traces (newest first). |
| `GET` | `/v1/traces/{trace_id}` | Get a single trace, including all spans. |
| `POST` | `/v1/traces/{trace_id}/analyze` | Run backward-trace analysis. |
| `GET` | `/v1/traces/{trace_id}/analysis` | Fetch a previously-stored analysis. |
| `POST` | `/v1/traces/{trace_id}/flag` | Flag a trace as bad; auto-derive an EvalCase. |
| `GET` | `/v1/eval/cases?limit` | List the self-grown eval set. |
| `GET` | `/health` | Liveness probe. |

---

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `FORENSICS_OPENAI_API_KEY` | _(required)_ | OpenAI API key. |
| `FORENSICS_EXTRACTION_MODEL` | `gpt-4o-mini` | Per-step model overrides. |
| `FORENSICS_CLASSIFICATION_MODEL` | `gpt-4o-mini` | |
| `FORENSICS_SUMMARIZATION_MODEL` | `gpt-4o-mini` | |
| `FORENSICS_JUDGE_MODEL` | `gpt-4o` | Used by the backward-trace analyzer. |
| `FORENSICS_DB_PATH` | `./forensics.sqlite3` | Trace + analyses index. |
| `FORENSICS_TRACES_DIR` | `./traces` | Per-trace JSON payloads. |
| `FORENSICS_API_PORT` | `8090` | Gateway port. |

---

## Performance targets

- **Trace overhead:** the `@traced` decorator adds a single `time.perf_counter()` pair, two dict assignments, and one Pydantic dump. We measure < 5% latency overhead per pipeline run on the bundled example, well within the spec's budget.
- **Trace size:** ~5KB per trace JSON for the 4-step example (single-document scale). Pruning hooks for very large outputs are documented in [`docs/ADR-002-trace-storage.md`](docs/ADR-002-trace-storage.md).
- **Mean time to root cause:** < 5 seconds for a 4-step trace at default concurrency (4 judge calls in parallel).
- **Trace volume:** SQLite + WAL handles 1K–10K traces/day on a single host. Beyond that, see the same ADR for the migration path.

---

## Project standards

- **Strict Pydantic interfaces** between every pipeline step (the spec's most important standard).
- **Decorator-based instrumentation** is intentionally one line per step.
- **Atomic feedback writes** — the SQLite transaction that flips `flagged=1` and inserts the new `EvalCase` is one BEGIN/COMMIT block. The on-disk trace JSON is rewritten before that transaction starts; a SQLite failure rolls the JSON back to its prior content.
- **Trace JSON schema is versioned** — `TraceRecord.schema_version: int = 1`. We bump only on incompatible changes; additive fields stay readable.
- **Type-safe.** `mypy --strict` with `pydantic.mypy`. `ruff` lint clean.
- **Tested.** Every public interface has a unit test; HTTP I/O is mocked with `httpx.MockTransport`.

---

## Architecture decision records

- [`docs/ADR-001-decorator-vs-context-manager.md`](docs/ADR-001-decorator-vs-context-manager.md) — Why a decorator with optional `ctx` injection instead of a manual `with span(...)` context manager.
- [`docs/ADR-002-trace-storage.md`](docs/ADR-002-trace-storage.md) — Why SQLite index + JSON files, not all-in-one SQLite or a real time-series store.
- [`docs/ADR-003-root-cause-strategy.md`](docs/ADR-003-root-cause-strategy.md) — Why "first quality cliff" over "lowest-scoring span overall" or "purely backward from final output".

---

## License

MIT — see [`LICENSE`](LICENSE).

---

## Acknowledgments

Built collaboratively with **Claude Opus 4.7** as a co-author. Architecture and code review benefited from Anthropic's models throughout.
