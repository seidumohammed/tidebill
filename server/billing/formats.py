from datetime import date


def format_day(value: date) -> str:
    return f"{value.day} {value:%b %Y}"


def format_money(minor: int, currency: str) -> str:
    return f"{currency} {minor // 100:,}.{minor % 100:02}"
