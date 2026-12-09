"""Bounded capability-tiered model selection policy for Razemind Intelligence Orchestration V2.

ModelSelector is strictly a stateless selection policy — NOT an orchestrator.
IntelligenceRouter remains the sole top-level orchestrator.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.ai.factory import CapabilityTier, resolve_model_for_tier
from app.core.config import Settings

SelectionMode = Literal[
    "deterministic_fast_path",
    "deterministic_grounded",
    "offline_fallback",
    "single_model",
    "capability_tiered",
]

_COMPLEX_REASONING_RE = re.compile(
    r"\b(?:trade[-\s]?offs?|root\s+cause|failure\s+mode|fmea|sizing|calculate|"
    r"dimensioning|architecture|system\s+design|compliance\s+audit|evaluate\s+and\s+compare|"
    r"multi[-\s]?criteria|pros\s+and\s+cons|diagnose|troubleshoot|why\s+does\b.*\bfail|"
    r"recommend\s+an?\s+architecture)\b",
    re.I,
)


@dataclass(frozen=True)
class ModelSelectionDecision:
    """Explicit capability-tier selection decision returned by ModelSelector."""

    tier: CapabilityTier
    tier_number: Literal[1, 2, 3]
    model: str
    mode: Literal["single_model", "capability_tiered"]
    reason: str
    max_retries: int
    requires_tier3: bool = False
    allow_fallback: bool = False
    fallback_tier: CapabilityTier | None = None
    fallback_model: str | None = None
    read_timeout_seconds: float | None = None
    total_timeout_seconds: float | None = None


class ModelSelector:
    """Bounded policy that maps task complexity, ambiguity, evidence & deadline to model tiers."""

    @staticmethod
    def is_single_model_config(settings: Settings) -> bool:
        """Return True when all capability tiers resolve to the same configured model."""
        m1 = resolve_model_for_tier(settings, tier="lightweight")
        m2 = resolve_model_for_tier(settings, tier="general")
        m3 = resolve_model_for_tier(settings, tier="reasoning")
        return m1 == m2 == m3

    @classmethod
    def select_classifier_policy(cls, settings: Settings) -> ModelSelectionDecision:
        """Stage-1 classification always uses Tier 1 (lightweight) with zero retries."""
        model = resolve_model_for_tier(settings, tier="lightweight")
        mode: Literal["single_model", "capability_tiered"] = (
            "single_model" if cls.is_single_model_config(settings) else "capability_tiered"
        )
        return ModelSelectionDecision(
            tier="lightweight",
            tier_number=1,
            model=model,
            mode=mode,
            reason="stage1_classification",
            max_retries=0,
            requires_tier3=False,
            allow_fallback=False,
            read_timeout_seconds=min(settings.ai_read_timeout_seconds, settings.ai_intent_timeout_seconds),
            total_timeout_seconds=min(settings.ai_total_timeout_seconds, settings.ai_intent_timeout_seconds),
        )

    @classmethod
    def select_synthesis_policy(
        cls,
        settings: Settings,
        *,
        intent: str,
        raw_text: str,
        has_grounded_blocks: bool = False,
        evidence_count: int = 0,
        is_ambiguous: bool = False,
        remaining_deadline_seconds: float | None = None,
    ) -> ModelSelectionDecision:
        """Select Tier 2 (general) or Tier 3 (reasoning) for Stage-2 synthesis."""
        text = raw_text.strip()
        single_model = cls.is_single_model_config(settings)
        mode: Literal["single_model", "capability_tiered"] = (
            "single_model" if single_model else "capability_tiered"
        )
        general_model = resolve_model_for_tier(settings, tier="general")
        reasoning_model = resolve_model_for_tier(settings, tier="reasoning")

        has_complex_reasoning = bool(_COMPLEX_REASONING_RE.search(text))
        is_multi_part = len(text) >= 260 or text.count("?") >= 2
        dense_evidence = has_grounded_blocks and evidence_count >= 4

        # Mandatory Tier 3: strict multi-criteria requirement analysis, multi-entity comparisons
        # with technical criteria, or explicit complex engineering trade-off/root-cause analysis.
        requires_tier3 = (
            intent == "requirement_analysis"
            or (intent == "comparison" and (has_complex_reasoning or evidence_count >= 2))
            or has_complex_reasoning
        )

        # Discretionary Tier 3: dense evidence synthesis or long/ambiguous multi-part questions
        # where Tier 2 is an acceptable pre-token fallback if Tier 3 fails transiently.
        prefers_tier3 = requires_tier3 or dense_evidence or is_multi_part or (
            is_ambiguous and len(text) >= 120
        )

        if (
            prefers_tier3
            and not requires_tier3
            and remaining_deadline_seconds is not None
            and remaining_deadline_seconds < 8.0
            and not single_model
        ):
            return ModelSelectionDecision(
                tier="general",
                tier_number=2,
                model=general_model,
                mode=mode,
                reason="tight_deadline_tier2",
                max_retries=settings.ai_max_retries,
                requires_tier3=False,
                allow_fallback=False,
                read_timeout_seconds=min(settings.ai_read_timeout_seconds, 20.0),
                total_timeout_seconds=min(settings.ai_total_timeout_seconds, 50.0),
            )

        if prefers_tier3:
            reason = (
                "complex_requirement_analysis"
                if intent == "requirement_analysis"
                else "complex_comparison"
                if intent == "comparison"
                else "complex_reasoning"
                if has_complex_reasoning
                else "dense_evidence_synthesis"
                if dense_evidence
                else "multi_part_or_ambiguous_complexity"
            )
            can_fallback = (not requires_tier3) and (general_model != reasoning_model)
            return ModelSelectionDecision(
                tier="reasoning",
                tier_number=3,
                model=reasoning_model,
                mode=mode,
                reason=reason,
                max_retries=settings.ai_max_retries,
                requires_tier3=requires_tier3,
                allow_fallback=can_fallback,
                fallback_tier="general" if can_fallback else None,
                fallback_model=general_model if can_fallback else None,
                read_timeout_seconds=settings.ai_read_timeout_seconds,
                total_timeout_seconds=min(settings.ai_total_timeout_seconds, 75.0),
            )

        reason = (
            "straightforward_grounded_synthesis"
            if has_grounded_blocks
            else "general_qa_synthesis"
        )
        return ModelSelectionDecision(
            tier="general",
            tier_number=2,
            model=general_model,
            mode=mode,
            reason=reason,
            max_retries=settings.ai_max_retries,
            requires_tier3=False,
            allow_fallback=False,
            read_timeout_seconds=min(settings.ai_read_timeout_seconds, 20.0),
            total_timeout_seconds=min(settings.ai_total_timeout_seconds, 50.0),
        )
