"""QAYTA 109 — Ерданның мәселе паспорттары бойынша аудандық жиынтық."""
import pandas as pd

OPEN_STATUSES = {
    "new", "sent_to_org", "assigned", "repair_reported", "returned_to_109",
    "open", "in_progress", "pending",
}
CATEGORY_LABELS = {
    "water": "Су / Вода",
    "electricity": "Электр / Электричество",
    "lighting": "Көше жарығы / Освещение",
    "road": "Жол / Дороги",
    "waste": "Қоқыс / Отходы",
    "heating": "Жылу / Отопление",
}
REQUIRED_COLUMNS = {
    "issue_id", "settlement", "category", "current_status", "is_reopened"
}


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if pd.isna(value):
        return False
    return str(value).strip().casefold() in {"true", "1", "yes", "иә"}


def get_area_summary(issues_df: pd.DataFrame, settlement: str) -> dict:
    """Бір issue_id-ді бір рет санап, елді мекеннің мәселе жиынтығын қайтарады.

    Міндетті өрістер: issue_id, settlement, category, current_status, is_reopened.
    Санат тек category бағанынан алынады; мәтіннен қайта санаттау жасалмайды.
    review_required өздігінен қайта ашылған мәселе болып саналмайды.
    """
    missing = REQUIRED_COLUMNS.difference(issues_df.columns)
    if missing:
        raise ValueError(f"Міндетті өрістер жоқ: {sorted(missing)}")

    area = issues_df.loc[
        issues_df["settlement"].fillna("").astype(str).str.casefold()
        == str(settlement).casefold()
    ].copy()
    area = area.drop_duplicates(subset=["issue_id"], keep="last")

    statuses = area["current_status"].fillna("").astype(str).str.strip().str.casefold()
    open_count = int(statuses.isin(OPEN_STATUSES).sum())
    reopened_count = int(area["is_reopened"].map(_as_bool).sum())

    category_counts = area["category"].fillna("uncategorized").astype(str).value_counts()
    top_categories = [
        {"category": CATEGORY_LABELS.get(category, category), "count": int(count)}
        for category, count in category_counts.head(3).items()
    ]
    return {
        "settlement": settlement,
        "total_issues": int(area["issue_id"].nunique()),
        "open_issues": open_count,
        "reopened_issues": reopened_count,
        "top_categories": top_categories,
    }
