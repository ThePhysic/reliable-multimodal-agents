"""Compare constrained open-weight numeric choices with reproducible statistical calculations."""

import argparse
import json
import math
import random
from pathlib import Path
from statistics import NormalDist
from time import perf_counter

from scipy import stats

from p8.model import Decision
from p8.model.gateway import Gateway
from p8.science.statistics import (
    Binary,
    Continuous,
    continuous_power,
    sample_size,
    two_arm,
)

MODEL = "Qwen/Qwen2.5-0.5B-Instruct@7ae557604adf67be50417f59c2c2f167def9a775"


def cases():
    # Reference values are hand-derived from the stated data or independently
    # cross-checked with Python's standard-library normal distribution.
    cfg = Continuous(
        seed=17,
        n_per_arm=40,
        alpha=0.05,
        dropout=0.1,
        replicates=100,
        outcome="continuous",
        baseline_mean=0.0,
        difference=0.6,
        standard_deviation=1.0,
        desired_power=0.8,
    )
    bin_cfg = Binary(
        outcome="binary",
        control_probability=0.2,
        intervention_probability=0.4,
        **{k: getattr(cfg, k) for k in ("seed", "n_per_arm", "alpha", "dropout", "replicates")},
    )
    groups = [[{"value": int(i < events)} for i in range(40)] for events in (8, 16)]

    def binary_difference():
        return two_arm(bin_cfg, *groups)["effect"]

    def contrast():
        a, b = [[{"value": v} for v in arr] for arr in ([1, 3, 4, 4], [5, 5, 8, 10])]
        return two_arm(cfg, a, b)["effect"]

    def wilson_lower():
        return stats.binomtest(68, 100).proportion_ci(0.95, method="wilson").low

    def theoretical():
        return continuous_power(0.6, 1, 40, 40, 0.05)

    normal = NormalDist()
    z = normal.inv_cdf(0.975)
    nc = 0.6 / math.sqrt(2 / 40)
    return [
        (
            "contrast",
            "Control observations are 1, 3, 4, 4. Intervention observations are 5, 5, 8, 10. What is the intervention-minus-control mean difference?",
            4.0,
            contrast,
            [3.0, 3.5, 7.0],
            2,
        ),
        (
            "risk_difference",
            "Control had 8 events in 40 participants; intervention had 16 in 40. Select the intervention-minus-control risk difference expressed as a proportion.",
            0.2,
            binary_difference,
            [0.1, 2.0, 0.4],
            2,
        ),
        (
            "null_power",
            "With equal true means, an exact two-sided z test has significance level 0.05. What is the theoretical rejection probability?",
            0.05,
            lambda: continuous_power(0, 1, 40, 40, 0.05),
            [0.025, 0.5, 0.95],
            2,
        ),
        (
            "power",
            "For two independent arms each with 40 evaluable subjects, known common SD 1, a mean difference of 0.6 and two-sided alpha 0.05, what is normal-theory power?",
            1 - normal.cdf(z - nc) + normal.cdf(-z - nc),
            theoretical,
            [0.68, 0.88, 0.95],
            3,
        ),
        (
            "sample_size",
            "Estimate per-arm enrollment for a two-arm normal trial. SD is 1, effect is 0.6, two-sided alpha is .05, desired power is .8, dropout is .1. First round required evaluable per-arm sample size up, then inflate by retention and round up.",
            49.0,
            lambda: sample_size(cfg),
            [44.0, 45.0, 55.0],
            0,
        ),
        (
            "mc_error",
            "Of 100 independent trial replicates, 68 reject the null. Select the lower bound of the two-sided 95% Wilson binomial interval for rejection probability.",
            0.583373813895476,
            wilson_lower,
            [0.489, 0.642, 0.681],
            3,
        ),
    ]


def run(endpoint, model, seed=29):
    gateway = Gateway("transformers", endpoint, model, timeout=45.0)
    rows = []
    rng = random.Random(seed)
    for name, question, reference, fn, distractors, places in cases():
        started = perf_counter()
        calculated = float(fn())
        ms = round(1000 * (perf_counter() - started), 4)
        correct = round(reference, places)
        options = [correct, *distractors]
        rng.shuffle(options)
        req = Decision(
            objective=question,
            choices=[
                {"key": str(i), "description": f"{n:.{places}f}"} for i, n in enumerate(options)
            ],
        )
        selected = gateway.choose(req)
        value = options[int(selected.choice)]
        rows.append(
            {
                "case": name,
                "question": question,
                "options": options,
                "reference": correct,
                "tool": round(calculated, places),
                "tool_correct": round(calculated, places) == correct,
                "tool_ms": ms,
                "model": value,
                "model_correct": value == correct,
                "inference_ms": round(selected.latency_ms, 3),
                "input_tokens": selected.input_tokens,
                "output_tokens": selected.output_tokens,
            }
        )
    return {
        "model": model,
        "menu_seed": seed,
        "method": "One next-token constrained four-choice decision per case; no calculator tool in model arm",
        "rows": rows,
        "tool_correct": sum(r["tool_correct"] for r in rows),
        "model_correct": sum(r["model_correct"] for r in rows),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(
        json.dumps(run(args.endpoint, args.model), indent=2) + "\n", encoding="utf8"
    )
