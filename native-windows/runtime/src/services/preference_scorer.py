from __future__ import annotations

from src.data_models import PreferenceProfile, ScheduleMetrics, ScoreBreakdown


DEFAULT_OBJECTIVE_WEIGHTS = {
    "teacher_gap_penalty": 1.0,
    "section_gap_penalty": 1.0,
    "load_balance_penalty": 0.8,
    "fairness_penalty": 0.8,
    "room_penalty": 1.0,
    "first_last_period_penalty": 0.6,
}


def effective_objective_weights(profile: PreferenceProfile | None) -> dict[str, float]:
    weights = dict(DEFAULT_OBJECTIVE_WEIGHTS)
    if not profile:
        return weights
    for key, value in (profile.objective_weights or {}).items():
        try:
            weights[key] = max(0.0, float(value))
        except Exception:
            continue
    return weights


def score_schedule_for_preferences(
    metrics: ScheduleMetrics,
    score_breakdown: ScoreBreakdown | None,
    profile: PreferenceProfile | None,
) -> float:
    breakdown = score_breakdown or ScoreBreakdown()
    weights = effective_objective_weights(profile)
    penalty_score = 0.0
    for key, weight in weights.items():
        penalty_score += float(getattr(breakdown, key, 0) or 0) * weight

    preferred_metrics = (profile.preferred_metrics if profile else {}) or {}
    distance_penalty = 0.0
    metric_map = {
        "gap_score": float(metrics.gap_score or 0.0),
        "load_balance_score": float(metrics.load_balance_score or 0.0),
        "fairness_score": float(metrics.fairness_score or 0.0),
    }
    for key, target in preferred_metrics.items():
        if key in metric_map:
            try:
                distance_penalty += abs(metric_map[key] - float(target))
            except Exception:
                continue

    return -penalty_score - distance_penalty


def explain_preference_fit(
    metrics: ScheduleMetrics,
    score_breakdown: ScoreBreakdown | None,
    profile: PreferenceProfile | None,
) -> list[str]:
    lines: list[str] = []
    if not profile or profile.review_count <= 0:
        lines.append("Δεν υπάρχει ακόμη αρκετό feedback για προσωποποιημένη φιλοσοφία.")
        return lines

    weights = effective_objective_weights(profile)
    top_weights = sorted(weights.items(), key=lambda item: item[1], reverse=True)[:3]
    if top_weights:
        readable = ", ".join(f"{name}={value:.2f}" for name, value in top_weights)
        lines.append(f"Οι ισχυρότερες προτιμήσεις που έχουν μάθει μέχρι τώρα είναι: {readable}.")

    preferred_metrics = profile.preferred_metrics or {}
    if preferred_metrics:
        fragments = []
        for key in ("gap_score", "load_balance_score", "fairness_score"):
            if key in preferred_metrics:
                fragments.append(f"{key}≈{float(preferred_metrics[key]):.2f}")
        if fragments:
            lines.append("Το ιστορικό υψηλών αξιολογήσεων δείχνει προτίμηση σε: " + ", ".join(fragments) + ".")

    lines.append(
        "Τρέχον πρόγραμμα: "
        f"gap_score={metrics.gap_score:.2f}, load_balance_score={metrics.load_balance_score:.2f}, "
        f"fairness_score={metrics.fairness_score:.2f}."
    )
    if score_breakdown:
        lines.append(
            "Penalty breakdown: "
            f"teacher_gap={score_breakdown.teacher_gap_penalty}, "
            f"section_gap={score_breakdown.section_gap_penalty}, "
            f"load_balance={score_breakdown.load_balance_penalty}, "
            f"fairness={score_breakdown.fairness_penalty}, "
            f"room={score_breakdown.room_penalty}."
        )
    return lines
