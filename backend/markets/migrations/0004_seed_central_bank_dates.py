"""Seed verified central-bank decision dates.

* FOMC decisions: 2 p.m. New York time on the second day of each meeting
  (federalreserve.gov; revised 2027 schedule of 12 Nov 2026 — the 26–27 Oct
  2027 meeting is a strategy meeting with no rate decision).
* SARB MPC announcements: SARB statement of 23 Sep 2026 lists the 2027 dates;
  statements are released mid-afternoon SAST (15:00 used as an approximation).
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from django.db import migrations

NY = ZoneInfo("America/New_York")
SAST = ZoneInfo("Africa/Johannesburg")
FED_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
SARB_URL = ("https://www.resbank.co.za/en/home/what-we-do/monetary-policy/"
            "monetary-policy-committee")

FOMC = [(2026, 12, 9), (2027, 1, 27), (2027, 3, 17), (2027, 4, 28), (2027, 6, 9),
        (2027, 7, 28), (2027, 9, 15), (2027, 11, 17), (2028, 1, 26)]
SARB = [(2027, 1, 28), (2027, 3, 18), (2027, 5, 27), (2027, 7, 22), (2027, 9, 29),
        (2027, 11, 25)]


def seed(apps, schema_editor):
    Event = apps.get_model("markets", "EconomicEvent")
    for y, m, d in FOMC:
        Event.objects.get_or_create(
            title="US Federal Reserve (FOMC) rate decision",
            at=datetime(y, m, d, 14, 0, tzinfo=NY),
            defaults={"region": "US", "impact": "high", "source_url": FED_URL})
    for y, m, d in SARB:
        Event.objects.get_or_create(
            title="SARB MPC rate decision",
            at=datetime(y, m, d, 15, 0, tzinfo=SAST),
            defaults={"region": "ZA", "impact": "high", "source_url": SARB_URL})


def unseed(apps, schema_editor):
    Event = apps.get_model("markets", "EconomicEvent")
    Event.objects.filter(title__in=["US Federal Reserve (FOMC) rate decision",
                                    "SARB MPC rate decision"]).delete()


class Migration(migrations.Migration):
    dependencies = [("markets", "0003_economic_events")]
    operations = [migrations.RunPython(seed, unseed)]
