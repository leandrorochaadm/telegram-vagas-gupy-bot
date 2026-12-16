"""Brasília time, used for every date shown in a job message."""
from datetime import timedelta, timezone

# Brazil has no daylight saving time since 2019
BRT = timezone(timedelta(hours=-3))
