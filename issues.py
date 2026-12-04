"""QAYTA 109 демо өтініштерін санаттау және мәселе паспорттарын құрастыру."""

import re
from collections import Counter
from math import sqrt

import pandas as pd


CATEGORY_KEYWORDS = {
    "water": ("су", "суы", "сумен", "құбыр", "вода", "воды", "водопровод", "труба"),
    "lighting": ("шам", "шамдар", "көше жарығы", "жарықтандыру", "фонарь", "фонари", "освещен", "светильник"),
    "electricity": ("электр", "кернеу", "жарық өш", "свет отключ", "нет света", "свет пропал"),
    "road": ("жол", "шұңқыр", "обочин", "дорог", "яма", "ямы", "выбоин", "асфальт"),
    "waste": ("қоқыс", "контейнер", "тазалау", "мусор", "отход", "уборк"),
    "heating": ("жылу", "батарея", "батареи", "отоплен", "теплоснабж", "радиатор"),
}
EXACT_WORDS = {"су", "суы", "шам"}
STATUS_ALIASES = {"open": "new", "closed": "resolved"}
OPEN_STATUSES = {
    "new", "sent_to_org", "assigned", "repair_reported", "returned_to_109",
    "in_progress", "pending",
}
ISSUE_COLUMNS = [
    "issue_id", "settlement", "category", "current_status", "is_reopened",
    "lat", "lon", "address", "accuracy",
]


def _demo_category(text: str) -> str:
    """Қазақша немесе орысша мәтіннен ереже бойынша санат ұсынады."""
    normalized = " ".join(text.casefold().split())
    words = set(re.findall(r"\w+", normalized))
    matches = {
        category: sum(
            keyword in words if keyword in EXACT_WORDS
            else bool(re.search(r"\b" + re.escape(keyword), normalized))
            for keyword in keywords
        )
        for category, keywords in CATEGORY_KEYWORDS.items()
    }
    return max(matches, key=matches.get) if any(matches.values()) else "other"


def build_issues(df: pd.DataFrame) -> pd.DataFrame:
    """Синтетикалық жазбалардан әр мәселе үшін бір паспорт қайтарады."""
    required = {"issue_id", "date", "text", "settlement", "status", "lat", "lon"}
    if missing := required.difference(df.columns):
        raise ValueError(f"Демо деректерінде бағандар жетіспейді: {sorted(missing)}")

    reports = df.copy()
    reports["issue_id"] = reports["issue_id"].astype("string").str.strip()
    reports = reports.loc[reports["issue_id"].notna() & reports["issue_id"].ne("")].copy()
    reports["date"] = pd.to_datetime(reports["date"], errors="coerce")
    reports["status"] = (
        reports["status"].fillna("").astype(str).str.strip().str.casefold().replace(STATUS_ALIASES)
    )
    reports["category"] = reports["text"].fillna("").astype(str).map(_demo_category)
    for column in ("lat", "lon"):
        reports[column] = pd.to_numeric(reports[column], errors="coerce")

    passports = []
    for issue_id, history in reports.sort_values(
        "date", kind="stable", na_position="first"
    ).groupby("issue_id", sort=False):
        latest = history.iloc[-1]
        recognized = history.loc[history["category"].ne("other"), "category"]
        resolved_before = history["status"].eq("resolved").shift(fill_value=False).cummax()
        passports.append({
            "issue_id": issue_id,
            "settlement": latest["settlement"],
            "category": recognized.iloc[-1] if not recognized.empty else "other",
            "current_status": latest["status"],
            "is_reopened": bool((resolved_before & history["status"].isin(OPEN_STATUSES)).any()),
            "lat": latest["lat"],
            "lon": latest["lon"],
            "address": latest.get("address", ""),
            "accuracy": "settlement",
        })
    return pd.DataFrame(passports, columns=ISSUE_COLUMNS)


def normalize_location(value: str) -> str:
    return " ".join(re.findall(r"\w+", value.casefold()))


def find_matching_issue(text, settlement, address, category, candidates):
    """Find a single sufficiently similar issue at the same specified address."""
    location = normalize_location(address)
    if not location or category == "other" or any(
        part in location for part in ("елді мекен орталығы", "орталық аумақ", "белгісіз")
    ):
        return None

    def grams(value):
        value = normalize_location(value)
        return Counter(value[i:i + 3] for i in range(len(value) - 2))

    query = grams(text)
    scores = {}
    for row in candidates:
        if normalize_location(row["settlement"]) != normalize_location(settlement):
            continue
        if normalize_location(row["address"]) != location or row["ai_category"] != category:
            continue
        reference = grams(row["text"])
        norm = sqrt(sum(v*v for v in query.values()) * sum(v*v for v in reference.values()))
        score = sum(v * reference[k] for k, v in query.items()) / norm if norm else 0
        issue_id = row["issue_id"]
        scores[issue_id] = max(scores.get(issue_id, 0), score)
    ordered = sorted(scores, key=scores.get, reverse=True)
    if not ordered or scores[ordered[0]] < 0.62:
        return None
    if len(ordered) > 1 and scores[ordered[0]] - scores[ordered[1]] < 0.08:
        return None
    return ordered[0]
