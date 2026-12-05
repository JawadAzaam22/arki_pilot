"""Single source of truth for soil texture names (Arabic), field-test hints and special soil features (R1)."""
from __future__ import annotations

SOIL_INFO = {
    "sand": ("رملية", "تتفتت ولا تتماسك حتى وهي مبلّلة"),
    "sandy_loam": ("رملية طميية", "تتماسك قليلاً وتتفتت بسهولة"),
    "loam": ("طميية", "ملمس متوازن ناعم؛ تتشكل كرة ثم تتفتت"),
    "silt_loam": ("غرينية طميية", "ناعمة كالطحين وتتماسك أكثر من الطميية"),
    "clay_loam": ("طينية طميية", "تتشكل شريطاً قصيراً قبل أن ينقطع"),
    "clay": ("طينية", "تتشكل شريطاً طويلاً وتتشقق عند الجفاف"),
}
SOIL_FEATURES = {"calcareous": "كلسية", "gypsiferous": "جبسية", "stony_shallow": "حصوية/ضحلة", "saline": "مالحة"}


def soil_options() -> list[dict]:
    return [{"key": k, "name_ar": n, "hint_ar": h} for k, (n, h) in SOIL_INFO.items()]


def feature_options() -> list[dict]:
    return [{"key": k, "name_ar": n} for k, n in SOIL_FEATURES.items()]


def clean_features(keys: list[str]) -> str:
    """Validate and serialise special soil features for storage (comma separated, sorted, unique)."""
    bad = [k for k in keys if k not in SOIL_FEATURES]
    if bad:
        raise ValueError(f"خاصية تربة غير معروفة: {', '.join(bad)}")
    return ",".join(sorted(set(keys)))
