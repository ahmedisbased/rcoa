from .date_rules import validate_view_date


def search_condition(search: str | None, columns: list[str]) -> str:
    """Build a literal, case-insensitive search condition for a view query."""
    if not search or not search.strip() or search.strip().lower() in {"none", "null"}:
        return ""

    value = search.strip().upper().replace("'", "''")
    expressions = [
        f"UPPER(CAST({column} AS VARCHAR(255))) LIKE '%{value}%'"
        for column in columns
    ]
    return f" AND ({' OR '.join(expressions)})"


def as_of_date_condition(date: str, table_name: str) -> str:
    """Select the latest available snapshot on or before a reporting date."""
    value = validate_view_date(date)
    date_expression = f"CAST('{value}' AS DATE)"
    return (
        f"START_DATE = (SELECT MAX(START_DATE) FROM {table_name} "
        f"WHERE START_DATE <= {date_expression})"
    )
