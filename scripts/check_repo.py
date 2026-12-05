import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_MB = 5
FORBIDDEN_NAMES = {".env"}
FORBIDDEN_SUFFIX = (".db", ".sqlite", ".sqlite3", ".joblib", ".pkl", ".pyc", ".log")
FORBIDDEN_PARTS = {"__pycache__", ".venv", "venv", ".pytest_cache", ".ruff_cache", "node_modules", ".idea", ".vscode"}
SECRET_PATTERNS = {
    "مفتاح AWS": re.compile(r"AKIA[0-9A-Z]{16}"),
    "رمز GitHub": re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"),
    "مفتاح خاص": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |)PRIVATE KEY-----"),
    "حساب خدمة Google": re.compile(r'"private_key"\s*:\s*"-----BEGIN'),
    "مفتاح Anthropic/OpenAI": re.compile(r"sk-[A-Za-z0-9_\-]{32,}"),
    "مسار شخصي (ويندوز)": re.compile(r"[A-Za-z]:\\Users\\[^\\\s]+\\"),
}
SELF = Path(__file__).name
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def candidate_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                         capture_output=True, text=True)
    if out.returncode != 0:
        print("⚠️ المجلد ليس مستودع git بعد؛ نفّذ: git init  ثم أعد التشغيل.")
        sys.exit(2)
    return [ROOT / line for line in out.stdout.splitlines() if line and (ROOT / line).is_file()]


def main() -> int:
    problems = []
    files = candidate_files()
    for f in files:
        rel = f.relative_to(ROOT).as_posix()
        if f.name in FORBIDDEN_NAMES or f.suffix in FORBIDDEN_SUFFIX or FORBIDDEN_PARTS & set(f.parts) or any(p.endswith("venv") for p in f.parts):
            problems.append(f"ملف يجب ألا يُرفع: {rel}")
            continue
        if f.stat().st_size > MAX_MB * 1024 * 1024:
            problems.append(f"ملف أكبر من {MAX_MB}MB ({f.stat().st_size / 1e6:.1f}MB): {rel} — استعمل Releases أو Git LFS")
            continue
        if f.name == SELF or f.suffix in (".pdf", ".png", ".jpg", ".zip", ".ttf"):
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for label, pat in SECRET_PATTERNS.items():
            if pat.search(text):
                problems.append(f"يبدو أنه {label} داخل: {rel}")
    if problems:
        print("❌ مشاكل قبل الرفع:")
        for p in problems:
            print("  -", p)
        return 1
    print(f"✅ المستودع نظيف: {len(files)} ملفاً سيدخل git، بلا أسرار ولا ملفات مؤقتة ولا ملفات ضخمة.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
