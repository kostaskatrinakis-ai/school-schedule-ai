from __future__ import annotations

import json
import os
import re
import uuid
from typing import Optional

from pydantic import BaseModel, Field

from src.data_models import (
    PreferenceFeedbackIntent,
    PreferenceProfile,
    ReviewSeverity,
    ScheduleReview,
    SchoolScheduleInput,
    SolveResult,
)


PREFERENCE_KEYWORDS = {
    "teacher_gap_penalty": ["κεν", "gap", "κενά", "κενο"],
    "section_gap_penalty": ["κεν", "gap", "μαθητ", "μαθητές"],
    "load_balance_penalty": ["ισορροπ", "balance", "φορτίο", "load"],
    "fairness_penalty": ["δίκαι", "fair", "μοιρασμ", "κατανομή"],
    "first_last_period_penalty": ["πρώτη", "τελευταία", "first", "last"],
    "room_penalty": ["αίθουσ", "room", "εργαστ", "lab"],
}


class PreferenceMemory(BaseModel):
    school_name: str = ""
    reviews: list[ScheduleReview] = Field(default_factory=list)
    weekly_schedule_profile: PreferenceProfile = Field(default_factory=PreferenceProfile)
    replanning_profile: PreferenceProfile = Field(default_factory=PreferenceProfile)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def load_preference_memory(path: str, school_name: str = "") -> PreferenceMemory:
    if not os.path.exists(path):
        return PreferenceMemory(school_name=school_name)
    try:
        with open(path, "r", encoding="utf-8") as file_obj:
            payload = json.load(file_obj)
        memory = PreferenceMemory.model_validate(payload)
        if school_name and not memory.school_name:
            memory.school_name = school_name
        return memory
    except Exception:
        return PreferenceMemory(school_name=school_name)


def save_preference_memory(path: str, memory: PreferenceMemory) -> None:
    with open(path, "w", encoding="utf-8") as file_obj:
        json.dump(memory.model_dump(mode="json"), file_obj, ensure_ascii=False, indent=2)


def interpret_feedback(comment: str, rating: int) -> PreferenceFeedbackIntent:
    normalized = _normalize(comment)
    positive: list[str] = []
    negative: list[str] = []
    weights: dict[str, float] = {}
    for weight_key, keywords in PREFERENCE_KEYWORDS.items():
        if any(keyword in normalized for keyword in keywords):
            if rating >= 4:
                positive.append(weight_key)
                weights[weight_key] = 1.15
            elif rating <= 2:
                negative.append(weight_key)
                weights[weight_key] = 1.30
    explanation = "Δεν εντοπίστηκαν ρητές προτιμήσεις από το feedback."
    if positive or negative:
        explanation = (
            "Το feedback χαρτογραφήθηκε σε preference signals: "
            f"positive={positive or []}, negative={negative or []}."
        )
    severity = ReviewSeverity.MEDIUM
    if rating <= 2:
        severity = ReviewSeverity.HIGH
    elif rating >= 4:
        severity = ReviewSeverity.LOW
    return PreferenceFeedbackIntent(
        keywords_positive=positive,
        keywords_negative=negative,
        recommended_weight_updates=weights,
        severity=severity,
        explanation=explanation,
    )


def _merge_profile(
    profile: PreferenceProfile,
    review: ScheduleReview,
    feedback_intent: PreferenceFeedbackIntent,
) -> PreferenceProfile:
    profile.review_count += 1

    for key in feedback_intent.keywords_positive:
        profile.positive_keywords[key] = int(profile.positive_keywords.get(key, 0)) + 1
    for key in feedback_intent.keywords_negative:
        profile.negative_keywords[key] = int(profile.negative_keywords.get(key, 0)) + 1
    for key, weight in feedback_intent.recommended_weight_updates.items():
        current = float(profile.objective_weights.get(key, 1.0))
        if review.rating >= 4:
            profile.objective_weights[key] = round((current + float(weight)) / 2.0, 3)
        elif review.rating <= 2:
            profile.objective_weights[key] = round(max(current, float(weight)), 3)

    metrics = review.metrics
    if metrics and review.rating >= 4:
        metric_values = {
            "gap_score": float(metrics.gap_score),
            "load_balance_score": float(metrics.load_balance_score),
            "fairness_score": float(metrics.fairness_score),
        }
        for key, value in metric_values.items():
            previous = profile.preferred_metrics.get(key)
            profile.preferred_metrics[key] = round(
                value if previous is None else (float(previous) + value) / 2.0,
                4,
            )
    return profile


def record_schedule_review(
    memory: PreferenceMemory,
    input_data: SchoolScheduleInput,
    solve_result: SolveResult,
    schedule_kind: str,
    rating: int,
    comment: str = "",
    schedule_id: Optional[str] = None,
    feedback_intent: Optional[PreferenceFeedbackIntent] = None,
) -> ScheduleReview:
    input_data.sync_core_from_legacy()
    feedback_intent = PreferenceFeedbackIntent.model_validate(
        feedback_intent.model_dump(mode="json") if feedback_intent is not None else interpret_feedback(comment=comment, rating=rating).model_dump(mode="json")
    )
    review = ScheduleReview(
        id=f"REV_{uuid.uuid4().hex[:10].upper()}",
        schedule_kind=schedule_kind,
        schedule_id=schedule_id or getattr(solve_result, "candidate_id", None),
        rating=rating,
        comment=comment,
        diagnostics=list(solve_result.diagnostics),
        metrics=solve_result.metrics,
        score_breakdown=solve_result.score_breakdown,
        replanning_metrics=solve_result.replanning_metrics,
        solver_rules_snapshot=input_data.solver_rules.model_dump(mode="json"),
        extracted_preferences=feedback_intent.keywords_positive + feedback_intent.keywords_negative,
        preference_weight_updates=dict(feedback_intent.recommended_weight_updates),
        preference_explanation=feedback_intent.explanation,
        preference_severity=feedback_intent.severity,
    )
    memory.reviews.append(review)
    if schedule_kind == "emergency":
        memory.replanning_profile = _merge_profile(memory.replanning_profile, review, feedback_intent)
    else:
        memory.weekly_schedule_profile = _merge_profile(memory.weekly_schedule_profile, review, feedback_intent)
    return review
