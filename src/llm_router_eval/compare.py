"""Offline ticket routing with measured dense inference work."""

import argparse
import csv
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from math import ceil
from pathlib import Path
from time import perf_counter_ns

import numpy as np

from .shared.callledger.ledger import ComputeLedger as Budget
from .shared.routing.policies import score_tier

GROUPS = {
    "billing": "refund credit reimbursement",
    "shipping": "track locate delivery",
    "access": "unlock reset login",
    "cancel": "cancel stop terminate",
}
LABELS = tuple(GROUPS)
VOCAB = {word: label for label, words in GROUPS.items() for word in words.split()}
WORDS = tuple(VOCAB) + ("instead",)
STRATEGIES = ("bag", "position", "router")


def examples():
    for word, label in VOCAB.items():
        yield word, label
        for previous in VOCAB:
            # Hold out all pairs sharing a synonym index in either direction.
            if WORDS.index(previous) % 3 == WORDS.index(word) % 3:
                continue
            yield f"{previous} instead {word}", label
            yield f"{previous} instead {word} now", label


def features(text, slots):
    vector = np.zeros((slots, len(WORDS)))
    for index, word in enumerate(reversed(text.lower().split())):
        if word in WORDS and (slots == 1 or index < slots):
            vector[index % slots, WORDS.index(word)] += 1
    return vector.ravel()


@dataclass
class Model:
    slots: int
    weights: np.ndarray

    @property
    def macs(self):
        return int(self.weights.size)

    def predict(self, text):
        scores = features(text, self.slots) @ self.weights
        if not np.isfinite(scores).all() or np.ptp(scores) < 1e-9:
            raise ValueError("no signal")
        return LABELS[int(scores.argmax())]


def fit(slots):
    x = np.stack([features(text, slots) for text, _ in examples()])
    y = np.array([[float(target == label) for label in LABELS] for _, target in examples()])
    return Model(slots, np.linalg.solve(x.T @ x + 0.1 * np.eye(x.shape[1]), x.T @ y))


def route(text):
    score = 3 if "instead" in text.lower().split() else 0
    tier = score_tier(score, 1.0, (0.75,) * 4, code_eligible=False)
    return "bag" if tier == "cheap" else "position"


def dispatch(text, strategy, models, budget):
    start = perf_counter_ns()
    if strategy not in STRATEGIES:
        raise ValueError("unknown strategy")
    first = route(text) if strategy == "router" else strategy
    order = [first]
    if strategy == "router":
        order.append("position" if first == "bag" else "bag")
    attempts = []
    answer = None
    for name in order:
        model = models[name]
        units = model.macs
        before = perf_counter_ns()
        if not budget.reserve(units):
            state = "denied"
            units = 0
        else:
            try:
                result = model.predict(text)
                if not isinstance(result, str) or result not in LABELS:
                    raise ValueError("invalid label")
                answer = result
                state = "ok"
            except (ValueError, RuntimeError, TimeoutError, ArithmeticError):
                state = "failed"
        attempts.append(dict(model=name, state=state, macs=units, ns=perf_counter_ns() - before))
        if answer is not None:
            break
    return dict(
        prediction=answer,
        attempts=attempts,
        macs=sum(a["macs"] for a in attempts),
        latency_ns=perf_counter_ns() - start,
        cost_usd=None,
    )


def summarize(rows):
    times = sorted(r["latency_ns"] for r in rows)
    return dict(
        n=len(rows),
        correct=sum(r["correct"] for r in rows),
        failed=sum(r["prediction"] is None for r in rows),
        fallback=sum(len(r["attempts"]) > 1 for r in rows),
        recovered=sum(len(r["attempts"]) > 1 and r["prediction"] is not None for r in rows),
        denied=sum(a["state"] == "denied" for r in rows for a in r["attempts"]),
        macs=sum(r["macs"] for r in rows),
        p95_ns=times[ceil(0.95 * len(times)) - 1] if times else None,
    )


def compare(cases, cap=None):
    cases = tuple(cases)
    models = {"bag": fit(1), "position": fit(4)}
    if cap is None:
        cap = len(cases) * models["position"].macs
    report = {}
    for strategy in STRATEGIES:
        with Budget(cap) as ledger:
            rows = []
            for i, (difficulty, target, text) in enumerate(cases):
                if difficulty not in ("easy", "hard") or target not in LABELS:
                    raise ValueError("invalid case")
                row = dispatch(text, strategy, models, ledger)
                rows.append(
                    dict(
                        case=i + 1,
                        difficulty=difficulty,
                        target=target,
                        correct=row["prediction"] == target,
                        **row,
                    )
                )
            report[strategy] = dict(
                cap=cap,
                breach=ledger.spent > cap,
                all=summarize(rows),
                **{
                    d: summarize([r for r in rows if r["difficulty"] == d])
                    for d in ("easy", "hard")
                },
                rows=rows,
            )
    return report


def trace(source, models, budget):
    """Consume native message steps. Never forward raw input fields."""
    steps = source.get("steps") if isinstance(source, dict) else None
    if not isinstance(steps, list) or not 1 <= len(steps) <= 100:
        raise ValueError("invalid steps")
    messages = []
    for i, step in enumerate(steps):
        if not isinstance(step, dict) or not isinstance(step.get("type"), str):
            raise ValueError("invalid step")
        if step.get("type") != "message":
            continue
        text = step.get("content")
        if not isinstance(text, str) or not 1 <= len(text) <= 512:
            raise ValueError("invalid content")
        messages.append((i, text))
    output = []
    for i, text in messages:
        row = dispatch(text, "router", models, budget)
        output.append(
            dict(
                idx=i,
                ts=datetime.now(UTC).isoformat(),
                type="tool_call",
                tool="router",
                actor="local",
                args=row,
            )
        )
    if not output:
        raise ValueError("no message")
    return dict(
        run_id="local-" + datetime.now(UTC).strftime("%Y%m%d%H%M%S%f"),
        agent_name="router",
        user_goal="ticket triage",
        steps=output,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cap", type=int)
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    if args.trace:
        try:
            with args.trace.open("rb") as f:
                raw = f.read(65537)
            if len(raw) > 65536:
                raise ValueError("trace too large")
            with Budget(4992 if args.cap is None else args.cap) as budget:
                result = trace(json.loads(raw), {"bag": fit(1), "position": fit(4)}, budget)
        except (OSError, ValueError, RecursionError):
            parser.error("invalid trace or budget")
    else:
        with Path("fixtures/heldout.csv").open(encoding="utf8") as stream:
            result = compare(list(csv.reader(stream)), args.cap)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
