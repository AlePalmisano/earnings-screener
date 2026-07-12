"""
Detect the current/next earnings season and label the reporting quarter.

Used to name the output report (Q{N}_{YEAR}) and to provide season context.
Derives the quarter from today's date against the schedule in config.yaml.

    python src/earnings_calendar.py
"""
from __future__ import annotations

import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils import get_logger  # noqa: E402

log = get_logger("calendar")


def current_season(today: date | None = None) -> dict:
    """
    Map today's date to the earnings season being screened.

    Seasons (screening windows) by month:
      Q1 reports ~ Apr (screen from March)
      Q2 reports ~ Jul (screen from mid-June)
      Q3 reports ~ Oct (screen from mid-Sept)
      Q4 reports ~ Jan (screen from mid-Dec)
    We label by the fiscal quarter whose results are about to be reported.
    """
    today = today or date.today()
    m = today.month
    year = today.year

    # (quarter_label, reporting_year) keyed by screening month.
    if m in (12,):
        quarter, ry = "Q4", year          # Dec: screening Q4, reports in Jan
    elif m in (1, 2):
        quarter, ry = "Q4", year - 1       # Jan/Feb: Q4 of prior year reporting
    elif m in (3, 4, 5):
        quarter, ry = "Q1", year
    elif m in (6, 7, 8):
        quarter, ry = "Q2", year
    else:  # 9, 10, 11
        quarter, ry = "Q3", year

    label = f"{quarter}_{ry}"
    log.info("current earnings season: %s (as of %s)", label, today.isoformat())
    return {"quarter": quarter, "year": ry, "label": label, "as_of": today.isoformat()}


if __name__ == "__main__":
    print(current_season())
