"""Builds the WHERE and ORDER BY clauses of the report lists."""

from datetime import timedelta


class Filter:
    """Collects conditions. Only values given as parameters may come from users."""

    def __init__(self):
        self.conditions = []
        self.params = []

    def add(self, condition, value):
        if value is not None:
            self.conditions.append(condition)
            self.params.append(value)

    def add_any_of(self, column, values):
        if values:
            placeholders = ", ".join(["%s"] * len(values))
            self.conditions.append(f"{column} IN ({placeholders})")
            self.params.extend(values)

    def add_search(self, columns, text):
        if text:
            matches = " OR ".join(f"LOCATE(%s, {column}) > 0" for column in columns)
            self.conditions.append(f"({matches})")
            self.params.extend([text] * len(columns))

    def add_dates(self, column, date_from, date_to):
        """Both dates are inclusive."""
        self.add(f"{column} >= %s", date_from)
        self.add(f"{column} < %s", date_to and date_to + timedelta(days=1))

    def where(self):
        return "WHERE " + " AND ".join(self.conditions) if self.conditions else ""


def order_by(sort_columns, sort, order, id_column):
    """sort must be a key of sort_columns, which maps it to a real column."""
    direction = "ASC" if order == "asc" else "DESC"
    return f"ORDER BY {sort_columns[sort]} {direction}, {id_column} DESC"
