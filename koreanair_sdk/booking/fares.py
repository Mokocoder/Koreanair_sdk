"""Search-bucket codes for ``commercialFareFamilies`` in /search/air-bounds.

Code format: ``<DOM|INT><cabin><tier>``

- ``cabin``: ``EY`` Economy, ``PY`` Premium Economy, ``PR`` Prestige, ``FR`` First
- ``tier``: ``1`` / ``2`` / ... ranks fare types within a cabin (regular, discount, special)
- ``PUS`` / ``PUD``: upgrade fares

Notes:

- The ``fareFamilyCode`` returned in search responses (e.g. ``CKRKRF1``) is the
  concrete fare to be issued; it does not map 1:1 to these search buckets.
- ``KE5xxx`` flight numbers are codeshare with LCCs (Jin Air, etc.) and have
  no Prestige/First availability.
"""
from __future__ import annotations

# Domestic
DOMESTIC: list[str] = ["DOMEY2", "DOMEY1", "DOMPR1"]    # economy + prestige
DOMESTIC_ECO: list[str] = ["DOMEY2", "DOMEY1"]          # economy only (codeshare-safe)
DOMESTIC_PRESTIGE: list[str] = ["DOMPR1"]               # KE-operated only

# International
INTL_ECO: list[str] = ["INTEY2", "INTEY1"]
INTL_PREMIUM_ECO: list[str] = ["INTPY2", "INTPY1"]
INTL_PRESTIGE: list[str] = ["INTPR2", "INTPR1"]
INTL_FIRST: list[str] = ["INTFR1"]
INTL_UPGRADE: list[str] = ["INTPUS", "INTPUD"]

# Award (mileage)
AWARD: list[str] = ["KEBONUSNEW"]
