from difflib import SequenceMatcher
from unicodedata import normalize

from sqlalchemy import ColumnElement, case, func, literal_column
from sqlalchemy.orm import InstrumentedAttribute


def name_key(name: str) -> str:
    text = normalize("NFKC", name).lower()
    return " ".join("".join(c if c.isalnum() else " " for c in text).split())


def sql_name_key(name: InstrumentedAttribute[str]) -> ColumnElement[str]:
    # PostgreSQL only supports its Unicode normalization function on UTF-8 databases.
    normalized = case(
        (
            func.current_setting("server_encoding") == "UTF8",
            func.normalize(name, literal_column("NFKC")),
        ),
        else_=name,
    )
    return func.btrim(
        func.regexp_replace(
            func.lower(normalized),
            "[^[:alnum:]]+",
            " ",
            "g",
        )
    )


def suggestion_score(request: str, candidate: str) -> float:
    numbered = tuple(word for word in request.split() if any(c.isdigit() for c in word))
    if numbered and numbered != tuple(
        word for word in candidate.split() if any(c.isdigit() for c in word)
    ):
        return 0.0
    if f" {request} " in f" {candidate} ":
        return 1.0
    score = SequenceMatcher(None, request, candidate, autojunk=False).ratio()
    return score if score >= 0.80 else 0.0
