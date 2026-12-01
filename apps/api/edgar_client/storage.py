from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[1]
ROOT = API_ROOT / "data"


def save_text(key: str, content: str) -> str:
    """Persist text under apps/api/data and return a portable relative path."""
    rel = Path("data") / key
    path = API_ROOT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return rel.as_posix()
