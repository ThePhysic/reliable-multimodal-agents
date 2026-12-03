"""Bounded two-arm simulations with explicit assumptions and reproducible synthetic rows."""

from __future__ import annotations

import math
from typing import Annotated, Literal

import numpy as np
import scipy
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from scipy import stats

from .sources import digest

CURRENT_PROTOCOL = "2"


class Assumptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    seed: int = Field(ge=0, le=2**32 - 1)
    n_per_arm: int = Field(ge=4, le=120)
    alpha: float = Field(ge=0.001, le=0.2)
    dropout: float = Field(ge=0, le=0.4)
    replicates: int = Field(ge=20, le=500)


class Continuous(Assumptions):
    outcome: Literal["continuous"]
    baseline_mean: float = Field(ge=-10000, le=10000)
    difference: float = Field(ge=-1000, le=1000)
    standard_deviation: float = Field(ge=0.001, le=1000)
    desired_power: float = Field(ge=0.51, le=0.99)


class Binary(Assumptions):
    outcome: Literal["binary"]
    control_probability: float = Field(ge=0, le=1)
    intervention_probability: float = Field(ge=0, le=1)


class Survival(Assumptions):
    outcome: Literal["survival"]
    control_hazard: float = Field(ge=0.001, le=10)
    intervention_hazard: float = Field(ge=0.001, le=10)
    horizon: float = Field(ge=0.01, le=1000)


Design = Annotated[Continuous | Binary | Survival, Field(discriminator="outcome")]
design_adapter = TypeAdapter(Design)


def generate(config):
    cfg = design_adapter.validate_python(config)
    rng = np.random.default_rng(np.random.SeedSequence([cfg.seed, 0]))
    rows = []
    for arm_number, name in enumerate(("control", "intervention")):
        if isinstance(cfg, Continuous):
            values = rng.normal(
                cfg.baseline_mean + arm_number * cfg.difference,
                cfg.standard_deviation,
                cfg.n_per_arm,
            )
        elif isinstance(cfg, Binary):
            probability = (cfg.control_probability, cfg.intervention_probability)[arm_number]
            values = rng.binomial(1, probability, cfg.n_per_arm)
        else:
            rate = (cfg.control_hazard, cfg.intervention_hazard)[arm_number]
            values = rng.exponential(1 / rate, cfg.n_per_arm)
        retained = rng.random(cfg.n_per_arm) >= cfg.dropout
        for value, present in zip(values, retained):
            y = float(value)
            row = {"participant": len(rows) + 1, "arm": name, "value": y if present else None}
            if isinstance(cfg, Survival):
                row["event"] = bool(y <= cfg.horizon) if present else None
                row["value"] = min(y, cfg.horizon) if present else None
            rows.append(row)
    return {"config": cfg.model_dump(), "rows": rows, "dataset_sha256": digest(rows)}


def continuous_power(delta, sd, na, nb, alpha):
    z = stats.norm.isf(alpha / 2)
    nc = delta / (sd * math.sqrt(1 / na + 1 / nb))
    return float(stats.norm.cdf(-z - nc) + stats.norm.sf(z - nc))


def sample_size(cfg, protocol=CURRENT_PROTOCOL):
    if cfg.difference == 0:
        return None
    factor = (stats.norm.isf(cfg.alpha / 2) + stats.norm.ppf(cfg.desired_power)) ** 2
    standardized = abs(cfg.difference) / cfg.standard_deviation
    # Preserve integer counts exactly across Python, JSON and browser clients.
    max_evaluable = math.floor((2**53 - 1) * (1 - cfg.dropout))
    if standardized < math.sqrt(2 * factor / max_evaluable):
        return None
    evaluable = math.ceil(2 * factor / standardized**2)
    if protocol == "2":
        evaluable = max(2, evaluable)
    return math.ceil(evaluable / (1 - cfg.dropout))


def values(rows, arm):
    return [r for r in rows if r["arm"] == arm and r["value"] is not None]


def two_arm(cfg, a, b, protocol=CURRENT_PROTOCOL):
    x = np.array([r["value"] for r in a])
    y = np.array([r["value"] for r in b])
    if min(len(x), len(y)) < 2:
        return {"estimable": False, "reason": "Fewer than two observed outcomes in an arm"}
    diff = float(np.mean(y) - np.mean(x))
    if isinstance(cfg, Continuous):
        se = float(cfg.standard_deviation * np.sqrt(1 / len(x) + 1 / len(y)))
        width = stats.norm.isf(cfg.alpha / 2) * se
        enrolled = sample_size(cfg, protocol)
        return {
            "estimable": True,
            "method": "Two-sided normal test with known common SD",
            "effect": diff,
            "interval": [diff - width, diff + width],
            "p": float(2 * stats.norm.sf(abs(diff / se))),
            "control_mean": float(np.mean(x)),
            "intervention_mean": float(np.mean(y)),
            "standardized_effect": diff / cfg.standard_deviation,
            "conditional_power": continuous_power(
                cfg.difference, cfg.standard_deviation, len(x), len(y), cfg.alpha
            ),
            "sample_size_per_arm_normal_approximation": enrolled,
            "sample_size_status": "estimated"
            if enrolled is not None
            else (
                "no effect assumed"
                if cfg.difference == 0
                else "exceeds exact JSON integer precision"
            ),
        }
    if isinstance(cfg, Binary):
        ta, tb = int(x.sum()), int(y.sum())
        pval = stats.fisher_exact([[ta, len(x) - ta], [tb, len(y) - tb]]).pvalue
        # Newcombe's unpaired risk-difference interval using separate Wilson bounds.
        la, ua = stats.binomtest(ta, len(x)).proportion_ci(1 - cfg.alpha, method="wilson")
        lb, ub = stats.binomtest(tb, len(y)).proportion_ci(1 - cfg.alpha, method="wilson")
        pa, pb = ta / len(x), tb / len(y)
        return {
            "estimable": True,
            "method": "Fisher exact test and Newcombe risk difference interval",
            "effect": diff,
            "interval": [diff - math.hypot(pb - lb, ua - pa), diff + math.hypot(ub - pb, pa - la)],
            "p": float(pval),
            "control_events": ta,
            "intervention_events": tb,
        }
    if not any(r["event"] for r in a + b):
        return {"estimable": False, "reason": "Zero observed events"}

    def censored(group):
        return stats.CensoredData.right_censored(
            [r["value"] for r in group], [not r["event"] for r in group]
        )

    ac, bc = censored(a), censored(b)
    statistic = stats.logrank(ac, bc)
    if not np.isfinite(statistic.pvalue):
        return {"estimable": False, "reason": "Log-rank variance is zero"}
    return {
        "estimable": True,
        "method": "Two-sided log-rank test and Kaplan–Meier estimate",
        "p": float(statistic.pvalue),
        "survival_at_horizon": {
            "control": float(stats.ecdf(ac).sf.evaluate(cfg.horizon)),
            "intervention": float(stats.ecdf(bc).sf.evaluate(cfg.horizon)),
        },
    }


def monte_carlo(cfg):
    """Independent replicates count indeterminate samples as unsuccessful trials."""
    r = np.random.default_rng(np.random.SeedSequence([cfg.seed, 1]))
    na, nb = r.binomial(cfg.n_per_arm, 1 - cfg.dropout, size=(2, cfg.replicates))
    eligible = (na >= 2) & (nb >= 2)
    z = stats.norm.isf(cfg.alpha / 2)
    if isinstance(cfg, Continuous):
        se = cfg.standard_deviation * np.sqrt(1 / np.maximum(na, 1) + 1 / np.maximum(nb, 1))
        reject = np.abs(r.normal(cfg.difference, se) / se) >= z
    elif isinstance(cfg, Binary):
        ta = r.binomial(na, cfg.control_probability)
        tb = r.binomial(nb, cfg.intervention_probability)
        reject = np.zeros(cfg.replicates, dtype=bool)
        for i in np.flatnonzero(eligible):
            reject[i] = (
                stats.fisher_exact([[ta[i], na[i] - ta[i]], [tb[i], nb[i] - tb[i]]]).pvalue
                <= cfg.alpha
            )
    else:
        reject = np.zeros(cfg.replicates, dtype=bool)
        for i in np.flatnonzero(eligible):
            groups = [
                [
                    {"value": min(v, cfg.horizon), "event": v <= cfg.horizon}
                    for v in r.exponential(1 / rate, n)
                ]
                for n, rate in ((na[i], cfg.control_hazard), (nb[i], cfg.intervention_hazard))
            ]
            result = two_arm(cfg, *groups)
            eligible[i] = result["estimable"]
            reject[i] = result.get("p", 1) <= cfg.alpha
    hits = int(np.sum(eligible & reject))
    lo, hi = stats.binomtest(hits, cfg.replicates).proportion_ci(0.95, method="wilson")
    return {
        "replicates": cfg.replicates,
        "rejections": hits,
        "indeterminate": int(np.sum(~eligible)),
        "estimated_power": hits / cfg.replicates,
        "mc_interval_95": [lo, hi],
    }


def analyze(dataset, focus="precision", *, protocol=CURRENT_PROTOCOL):
    if protocol not in {"1", "2"}:
        raise ValueError("Unsupported statistical protocol")
    cfg = design_adapter.validate_python(dataset["config"])
    if digest(dataset["rows"]) != dataset["dataset_sha256"]:
        raise ValueError("Synthetic rows do not match recorded checksum")
    a, b = (values(dataset["rows"], name) for name in ("control", "intervention"))
    point = two_arm(cfg, a, b, protocol)
    sensitivity = None
    if isinstance(cfg, Continuous):
        n = max(2, round(cfg.n_per_arm * (1 - cfg.dropout)))
        sensitivity = [
            {
                "difference": cfg.difference * scale,
                "power": continuous_power(
                    cfg.difference * scale, cfg.standard_deviation, n, n, cfg.alpha
                ),
            }
            for scale in (0.75, 1, 1.25)
        ]
    mc = monte_carlo(cfg)
    if focus == "precision":
        diagnostic = {
            "measure": "Monte Carlo interval width",
            "value": mc["mc_interval_95"][1] - mc["mc_interval_95"][0],
        }
    elif focus == "attrition":
        diagnostic = {
            "measure": "Observed attrition difference (intervention minus control)",
            "value": (len(a) - len(b)) / cfg.n_per_arm,
        }
    else:
        raise ValueError("Unknown sensitivity focus")
    return {
        "type": "simulation",
        "diagnostic": diagnostic,
        "schema": 1,
        **dataset,
        "analysis": point,
        "monte_carlo": mc,
        "evaluable": {"control": len(a), "intervention": len(b)},
        "sensitivity": sensitivity,
        "focus": focus,
        "tool_versions": {"numpy": np.__version__, "scipy": scipy.__version__, "protocol": protocol},
        "limitations": [
            "Equal allocation, independent observations and missing-completely-at-random dropout.",
            "Synthetic outcomes describe the entered assumptions. Power estimates carry Monte Carlo error.",
        ],
    }


def verify_simulation(artifact, expected_request=None):
    try:
        return _verify_simulation(artifact, expected_request)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as error:
        return {"verified": False, "errors": [f"Invalid simulation artifact: {error}"], "artifact": artifact}


def _verify_simulation(artifact, expected_request):
    protocol = artifact["tool_versions"]["protocol"]
    if expected_request is not None and any(
        artifact.get(key) != expected_request[key] for key in ("config", "focus")
    ):
        return {"verified": False, "errors": ["Simulation differs from the requested assumptions or diagnostic"], "artifact": artifact}
    original = generate(artifact["config"])
    errors = []
    if (
        artifact["dataset_sha256"] != original["dataset_sha256"]
        or artifact["rows"] != original["rows"]
    ):
        errors.append("The seed and assumptions do not reproduce the dataset")
    expected = analyze(original, artifact["focus"], protocol=protocol)
    if expected_request and expected_request.get("protocol", protocol) != protocol:
        errors.append("Simulation differs from the requested statistical protocol")
    if set(artifact) != set(expected):
        errors.append("Unexpected or missing simulation artifact fields")
    for key in (
        "type",
        "schema",
        "analysis",
        "monte_carlo",
        "evaluable",
        "sensitivity",
        "tool_versions",
        "limitations",
        "diagnostic",
    ):
        if artifact.get(key) != expected[key]:
            errors.append(f"Recomputed {key} differs")
    point = artifact["analysis"]
    if point["estimable"] and "effect" in point:
        a, b = (values(original["rows"], name) for name in ("control", "intervention"))
        # An intercept plus treatment indicator independently recovers the mean contrast.
        design = np.column_stack((np.ones(len(a) + len(b)), [0] * len(a) + [1] * len(b)))
        beta = np.linalg.lstsq(design, [r["value"] for r in a + b], rcond=None)[0][1]
        if not math.isclose(beta, point["effect"], abs_tol=1e-9):
            errors.append("Independent regression contrast differs")
    return {"verified": not errors, "errors": errors, "artifact": artifact}


def simulate(config):
    return analyze(generate(config))
