"""Bound phrases: pieces on one line that read as one value (a figure and its unit, a range, a date,
a currency sign or code and its figure), as spans a column gutter should not part."""

from __future__ import annotations

import re
from collections.abc import Sequence

from cltrplusf.tables.bands import figure
from cltrplusf.tables.header import apart
from cltrplusf.tables.model import Extent, Piece

SYMBOLS = ("$", "U.S.$", "£", "€", "₹")  # sorted
CODES = (  # ISO 4217 currencies, and CNH (offshore yuan); sorted
    "AED",
    "AFN",
    "ALL",
    "AMD",
    "ANG",
    "AOA",
    "ARS",
    "AUD",
    "AWG",
    "AZN",
    "BAM",
    "BBD",
    "BDT",
    "BGN",
    "BHD",
    "BIF",
    "BMD",
    "BND",
    "BOB",
    "BRL",
    "BSD",
    "BTN",
    "BWP",
    "BYN",
    "BZD",
    "CAD",
    "CDF",
    "CHF",
    "CLP",
    "CNH",
    "CNY",
    "COP",
    "CRC",
    "CUC",
    "CUP",
    "CVE",
    "CZK",
    "DJF",
    "DKK",
    "DOP",
    "DZD",
    "EGP",
    "ERN",
    "ETB",
    "EUR",
    "FJD",
    "FKP",
    "GBP",
    "GEL",
    "GHS",
    "GIP",
    "GMD",
    "GNF",
    "GTQ",
    "GYD",
    "HKD",
    "HNL",
    "HTG",
    "HUF",
    "IDR",
    "ILS",
    "INR",
    "IQD",
    "IRR",
    "ISK",
    "JMD",
    "JOD",
    "JPY",
    "KES",
    "KGS",
    "KHR",
    "KMF",
    "KPW",
    "KRW",
    "KWD",
    "KYD",
    "KZT",
    "LAK",
    "LBP",
    "LKR",
    "LRD",
    "LSL",
    "LYD",
    "MAD",
    "MDL",
    "MGA",
    "MKD",
    "MMK",
    "MNT",
    "MOP",
    "MRU",
    "MUR",
    "MVR",
    "MWK",
    "MXN",
    "MYR",
    "MZN",
    "NAD",
    "NGN",
    "NIO",
    "NOK",
    "NPR",
    "NZD",
    "OMR",
    "PAB",
    "PEN",
    "PGK",
    "PHP",
    "PKR",
    "PLN",
    "PYG",
    "QAR",
    "RON",
    "RSD",
    "RUB",
    "RWF",
    "SAR",
    "SBD",
    "SCR",
    "SDG",
    "SEK",
    "SGD",
    "SHP",
    "SLE",
    "SLL",
    "SOS",
    "SRD",
    "SSP",
    "STN",
    "SVC",
    "SYP",
    "SZL",
    "THB",
    "TJS",
    "TMT",
    "TND",
    "TOP",
    "TRY",
    "TTD",
    "TWD",
    "TZS",
    "UAH",
    "UGX",
    "USD",
    "UYU",
    "UZS",
    "VED",
    "VES",
    "VND",
    "VUV",
    "WST",
    "XAF",
    "XCD",
    "XCG",
    "XOF",
    "XPF",
    "YER",
    "ZAR",
    "ZMW",
    "ZWG",
    "ZWL",
)
SIGNS = frozenset((*SYMBOLS, *CODES))
_MOST = 5  # pieces one phrase joins at most

_NUM = r"[(\[]?[-+]?\d[\d,]*(?:\.\d+)?%?[)\]]?"
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?"
    r"|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
)
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_DATE = (
    rf"(?:{_DAY}\s+{_MONTH},?\s+\d{{4}}|{_MONTH}\s+{_DAY},?\s+\d{{4}}"
    rf"|\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{2,4}}|\d{{1,2}}-{_MONTH}-\d{{2,4}}"
    r"|(?:FY\s?)?\d{4}\s*[-–]\s*\d{2,4})"
)
_TO = r"(?:\s*[-–—]\s*|\s+to\s+)"
_POINT = rf"(?:{_DATE}|{_NUM})"
_UNIT = rf"{_NUM}(?:{_TO}{_NUM})?\s+(?:years?|months?|days?|weeks?|hours?|times)"
BOUND = re.compile(rf"{_UNIT}|{_POINT}{_TO}{_POINT}|{_DATE}", re.IGNORECASE)


def spans(line: Sequence[Piece], join: float, walls: Sequence[float] = ()) -> list[Extent]:
    """A line's bound phrases as x-ranges, left to right: pieces no more than `join` points apart
    whose text, joined, is a figure and its unit, a range or a date (`BOUND`), longest first; and a
    currency sign with the figure printed next after it, at any distance; none across a drawn
    line (`walls`)."""
    ordered = sorted(line, key=lambda p: p.box[0])
    out: list[Extent] = []
    i = 0
    while i < len(ordered):
        first = ordered[i]
        if (
            first.text.strip() in SIGNS
            and i + 1 < len(ordered)
            and figure(ordered[i + 1].text)
            and not apart(first, ordered[i + 1], float("inf"), walls)
        ):
            out.append((first.box[0], ordered[i + 1].box[2]))
            i += 2
            continue
        end = None
        for j in range(i + 1, min(i + _MOST, len(ordered))):
            if apart(ordered[j - 1], ordered[j], join, walls):
                break
            if BOUND.fullmatch(" ".join(p.text.strip() for p in ordered[i : j + 1])):
                end = j
        if end is None:
            i += 1
        else:
            out.append((first.box[0], ordered[end].box[2]))
            i = end + 1
    return out
