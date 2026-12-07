"""The calendar of a plant run.

A plant run starts on a day of the weather year (2025, plant/model/weather.py) at an hour of that day
(`t_day0_h`). The ledger needs calendar time for three things: the 30 min demand blocks, the
time-of-day bands of the tariff, and the financial year (April to March) of the grid carbon factor.
"""
import datetime as dt

YEAR = 2025                     # the year of the site weather file
EPOCH = dt.datetime(YEAR, 1, 1)


class Clock:
    """Plant seconds to calendar seconds since 1 January of the weather year, 00:00."""

    def __init__(self, day_of_year, t_day0_h):
        self.day_of_year = int(day_of_year)
        self.t_day0_h = float(t_day0_h)
        self.offset = self.day_of_year * 86400.0 + self.t_day0_h * 3600.0

    @classmethod
    def of_plant(cls, plant):
        return cls(plant.wx.h0 // 24 if hasattr(plant, "wx") else 0, plant.t_day0_h)

    def abs_s(self, t_plant):
        return self.offset + t_plant

    def plant_s(self, t_abs):
        return t_abs - self.offset


def when(t_abs):
    return EPOCH + dt.timedelta(seconds=float(t_abs))


def hour_of_day(t_abs):
    return (t_abs % 86400.0) / 3600.0


def date_of(t_abs):
    return when(t_abs).date().isoformat()


def fiscal_year(t_abs):
    """The Indian financial year of a time, as "2025-26" (April to March)."""
    d = when(t_abs)
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{(y + 1) % 100:02d}"


def tod_band(hour, bands):
    """The time-of-day band of an hour: (name, factor). A band can pass midnight (22 to 6)."""
    for b in bands:
        a, z = b["from_h"], b["to_h"]
        inside = a <= hour < z if a < z else (hour >= a or hour < z)
        if inside:
            return b["name"], b["factor"]
    raise ValueError(f"no time-of-day band holds hour {hour}")
