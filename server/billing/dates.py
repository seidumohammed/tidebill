from calendar import monthrange
from datetime import date

from .models import Interval


def next_period_end(start: date, interval: str, anchor_day: int) -> date:
    """The day the period beginning on `start` ends, which is also the first day of the next one.

    anchor_day is the day of the month the customer first paid. Short months use their last day,
    then billing returns to the anchor: 31 January, 28 February, 31 March.
    """
    months = 12 if interval == Interval.YEAR else 1
    year, month = divmod(start.year * 12 + start.month - 1 + months, 12)
    month += 1
    return date(year, month, min(anchor_day, monthrange(year, month)[1]))
