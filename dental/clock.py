"""The practices are in England, so every time in the dental demo is UK time (Europe/London, with
British Summer Time), never the machine's or the cloud server's clock. Times are naive datetimes in UK
wall-clock time, the same form the diary stores ("2026-12-29 10:00")."""
import datetime as dt
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")


def to_uk(moment):
    """An aware datetime -> naive UK wall-clock time."""
    return moment.astimezone(UK).replace(tzinfo=None, microsecond=0)


def now():
    return to_uk(dt.datetime.now(dt.timezone.utc))


def today():
    return now().date()
