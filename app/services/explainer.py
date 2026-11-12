from datetime import datetime, timezone
from typing import Optional


class ExplanationError(ValueError):
    pass


def _label(x: float) -> str:
    return "مرتفعة" if x >= 0.7 else "متوسطة" if x >= 0.45 else "منخفضة"


def explain(*, action: str, reason: str, sources: list[str], evidence: float, limitations: list[str],
            data_as_of: Optional[str] = None, model_version: str = "rules-v0",
            details: Optional[dict] = None, available: bool = True, **extra) -> dict:
    if not (reason and sources and limitations):
        raise ExplanationError("كل توصية يجب أن تحمل: السبب والمصادر والقيود")
    ev = round(max(0.0, min(1.0, float(evidence))), 2)
    return {
        "available": available,
        "action": action,
        "reason": reason,
        "sources": sources,
        "confidence": ev,
        "confidence_label": _label(ev),
        "confidence_kind": "evidence_strength",
        "limitations": limitations,
        "data_as_of": data_as_of,
        "model_version": model_version,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "details": details or {},
        **extra,
    }


def unavailable(action: str, reason: str, sources: Optional[list[str]] = None,
                limitations: Optional[list[str]] = None) -> dict:
    return explain(
        action=action, reason=reason, sources=sources or ["بيانات الأرض المسجّلة"], evidence=0.0,
        limitations=limitations or ["لا يمكن إصدار تقدير بدون هذه البيانات"], available=False,
    )
