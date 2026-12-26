"""`gold_checks`: each sanity check over a gold table, accepted findings, and the gold on disk."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import gold_checks
import pytest
from gold import Gold, Outside, read_gold
from gold_checks import (
    ACCEPTED,
    CHECKS,
    FILE_CHECKS,
    FORMS,
    PAGE_CHECKS,
    Finding,
    Printed,
    file_findings,
    page_findings,
    stale_acceptances,
    stale_holds,
)

from cltrplusf.tables.model import Grid, GridCell, Note


def _grid(rows: Sequence[Sequence[str]], header: int = 1, **kw: object) -> Grid:
    cells = tuple(GridCell(r, k, text) for r, row in enumerate(rows) for k, text in enumerate(row))
    return Grid(cells, header, **kw)  # type: ignore[arg-type]


def _gold(grid: Grid, **kw: object) -> Gold:
    return Gold("annual/X-FY26.pdf", 5, 0, "tune", grid, **kw)  # type: ignore[arg-type]


_SUMMED = [["Particulars", "2026"], ["Cash", "10"], ["Bank", "20"], ["Total", "30"]]


def _cells(*cells: GridCell, header: int = 1) -> Gold:
    return _gold(Grid(tuple(cells), header))


@pytest.mark.parametrize(
    ("check", "gold", "found"),
    [
        pytest.param("grid", _gold(_grid(_SUMMED)), 0, id="a plain grid is well formed"),
        pytest.param(
            "grid",
            _cells(GridCell(0, 0, "a", cols=2), GridCell(0, 1, "b"), GridCell(1, 0, "c")),
            1,
            id="two cells over one position",
        ),
        pytest.param(
            "grid", _cells(GridCell(0, 0, "a", rows=0), GridCell(1, 0, "b")), 1, id="a zero span"
        ),
        pytest.param("grid", _gold(_grid([["a"]], header=2)), 1, id="a header past the grid"),
        pytest.param("empty", _gold(_grid(_SUMMED)), 0, id="every row and column worded"),
        pytest.param("empty", _gold(_grid([*_SUMMED, ["", ""]])), 1, id="an empty body row"),
        pytest.param("empty", _gold(_grid([[*r, ""] for r in _SUMMED])), 1, id="an empty column"),
        pytest.param(
            "empty", _gold(_grid([["", ""], *_SUMMED[1:]])), 0, id="an empty header row is allowed"
        ),
        pytest.param(
            "notes",
            _gold(_grid([["a", "1<sup>*</sup>"]], header=0, notes=(Note("*", "see"),))),
            0,
            id="a raised mark and its note",
        ),
        pytest.param(
            "notes",
            _gold(_grid([["a", "1<sup>#</sup>"]], header=0, notes=(Note("*", "see"),))),
            2,
            id="a mark without a note, and a note marking no cell",
        ),
        pytest.param(
            "notes",
            _gold(
                _grid(
                    [["a<sup>(1)(2)</sup>", "1"]],
                    header=0,
                    notes=(Note("(1)", "one"), Note("(2)", "two")),
                )
            ),
            0,
            id="two marks printed together, each with its note",
        ),
        pytest.param(
            "notes",
            _gold(_grid([["a*", "1"]], header=0, notes=(Note("*", "see"),))),
            0,
            id="a mark printed full size points to its note",
        ),
        pytest.param(
            "notes",
            _gold(
                _grid([["a", "1"]], header=0, title="Training<sup>#</sup>", notes=(Note("#", "x"),))
            ),
            0,
            id="a note marking the title",
        ),
        pytest.param(
            "notes",
            _gold(_grid([["Brand<sup>®</sup>", "1"]], header=0)),
            0,
            id="a raised trademark sign is no mark",
        ),
        pytest.param(
            "title", _gold(_grid(_SUMMED, title="Cash")), 0, id="a title apart from the header"
        ),
        pytest.param(
            "title",
            _gold(_grid(_SUMMED, title="Particulars 2026")),
            1,
            id="a title that is the header row",
        ),
        pytest.param(
            "title",
            _gold(_grid(_SUMMED), outside=Outside(title=4)),
            1,
            id="a title printed outside but not stated",
        ),
        pytest.param("unit", _gold(_grid(_SUMMED, unit="(₹ in crore)")), 0, id="a scale"),
        pytest.param(
            "unit", _gold(_grid(_SUMMED, unit="(in metric tonnes)")), 0, id="an (in ...) unit"
        ),
        pytest.param("unit", _gold(_grid(_SUMMED, unit="Amounts")), 1, id="a unit stating none"),
        pytest.param(
            "unit",
            _gold(_grid(_SUMMED), outside=Outside(unit=4)),
            1,
            id="a unit printed outside but not stated",
        ),
        pytest.param("text", _gold(_grid([["<30 years", "1"]])), 0, id="a < that is no tag"),
        pytest.param("text", _gold(_grid([["a ", "1"]])), 1, id="a space at the end"),
        pytest.param("text", _gold(_grid([["a  b", "1"]])), 1, id="two spaces"),
        pytest.param("text", _gold(_grid([["<b>a</b>", "1"]])), 1, id="a tag but sup"),
        pytest.param("text", _gold(_grid([["a", "1"]], title="T\nU")), 1, id="a broken title"),
        pytest.param(
            "serial",
            _gold(_grid([["Sr. No.", "Item"], ["1.", "Cash"], ["2.", "Bank"]])),
            0,
            id="serials under their own heading",
        ),
        pytest.param(
            "serial",
            _gold(_grid([["", "Item"], ["1.", "Cash"], ["2.", "Bank"]])),
            1,
            id="serials with no heading of their own",
        ),
        pytest.param(
            "serial",
            _gold(_grid([["1. Cash", "10"], ["2. Bank", "20"]], header=0)),
            0,
            id="serials joined to their labels",
        ),
    ],
)
def test_file_checks(check: str, gold: Gold, found: int) -> None:
    findings = FILE_CHECKS[check](gold)
    assert len(findings) == found, findings


def _sums(*rows: tuple[str, str], header: int = 1) -> Gold:
    return _gold(_grid([("Particulars", "2026"), *rows], header=header))


def _aoc1(*rows: tuple[str, str], title: str = "Part A: Subsidiaries") -> Gold:
    return _gold(_grid([["Name of the Subsidiary", "X Ltd"], *map(list, rows)], title=title))


def _inventories(change: str, title: str = "27. Changes in Inventories of Finished Goods") -> Gold:
    rows = [
        ("Inventories (At Close)", ""),
        ("Finished Goods", "52,800"),
        ("Work-in-Progress", "55,548"),
        ("Total", "1,08,348"),
        ("Inventories (At Commencement)", ""),
        ("Finished Goods", "54,539"),
        ("Work-in-Progress", "48,183"),
        ("Total", "1,02,722"),
        ("Opening Stock of Subsidiaries acquired", "703"),
        ("Others", "40"),
        ("Total", "1,03,465"),
        ("Total", change),
    ]
    return _gold(_grid([["Particulars", "2023-24"], *map(list, rows)], title=title))


_AOC1_FIELDS = (
    ("4. Share Capital", "88.00"),
    ("5. Reserves & Surplus", "1231.89"),
    ("6. Total Assets", "2355.91"),
    ("7. Total Liabilities (excluding Total Equity)", "1036.02"),
)


@pytest.mark.parametrize(
    ("gold", "found"),
    [
        pytest.param(_gold(_grid(_SUMMED)), 0, id="a total of the rows above"),
        pytest.param(
            _sums(
                ("Cash", "10"),
                ("Bank", "20"),
                ("Total", "30"),
                ("Reconciliation", ""),
                ("Total as above", "30"),
                ("Add: Loans", "5"),
                ("Total as per Balance Sheet", "35"),
            ),
            0,
            id="a total restated to open a reconciliation, and added on",
        ),
        pytest.param(
            _sums(("Cash", "10"), ("Bank", "20"), ("Total", "30"), ("Total as above", "40")),
            0,
            id="a total with no line items of its own a measure, whatever it prints",
        ),
        pytest.param(
            _sums(("Cash", "10"), ("Bank", "20"), ("Total", "30"), ("Loans", "5"), ("Total", "30")),
            1,
            id="nor one with rows since that it does not add",
        ),
        pytest.param(_sums(("Cash", "10"), ("Bank", "20"), ("Total", "32")), 1, id="two off"),
        pytest.param(
            _sums(("Cash", "10.1"), ("Bank", "20.1"), ("Total", "30.3")), 0, id="one unit: rounding"
        ),
        pytest.param(
            _sums(("Cash", "10"), ("Less: provisions", "2"), ("Net", "8")),
            0,
            id="a Less row taken away, a bare Net a total",
        ),
        pytest.param(
            _sums(
                ("Cash", "10"),
                ("Bank", "20"),
                ("Sub-total", "30"),
                ("Loans", "5"),
                ("Total", "35"),
            ),
            0,
            id="a subtotal stands for the rows it adds",
        ),
        pytest.param(
            _sums(
                ("Balance as at 1 April", "100"),
                ("Profit", "10"),
                ("Other comprehensive income", "2"),
                ("Total comprehensive income", "12"),
                ("Dividend", "(5)"),
                ("Balance as at 31 March", "107"),
            ),
            0,
            id="a total of the rows just above, a balance carried forward",
        ),
        pytest.param(
            _sums(("Cash", "10"), ("Less: provisions", "(2)"), ("Net", "8")),
            0,
            id="a Less row printed in brackets is taken away once",
        ),
        pytest.param(
            _sums(
                ("Profit", "10"),
                ("Less: Appropriations", ""),
                ("Dividend", "3"),
                ("Reserve", "2"),
                ("Total", "5"),
            ),
            0,
            id="the rows under a Less heading taken away",
        ),
        pytest.param(
            _sums(
                ("Assets", "10"),
                ("Total", "10"),
                ("Less: liabilities", ""),
                ("Loans", "3"),
                ("Total", "3"),
                ("Total", "7"),
            ),
            0,
            id="a Less section's own total taken away from then on",
        ),
        pytest.param(
            _sums(
                ("Profit", "10"),
                ("Less: Appropriations", ""),
                ("Dividend", "3"),
                ("Total", "3"),
                ("Net", "10"),
            ),
            1,
            id="a Less section's own total taken away in full",
        ),
        pytest.param(
            _sums(("Scope 1", "10"), ("Total Scope 1", "10"), ("Total Scope 2", "7")),
            0,
            id="a measure named Total straight after a total",
        ),
        pytest.param(
            _sums(
                ("Cash", "10"),
                ("Sub-total", "10"),
                ("Loans", "5"),
                ("Sub-total", "5"),
                ("Grand Total", "15"),
            ),
            0,
            id="a grand total of the subtotals above",
        ),
        pytest.param(
            _sums(("Cash", "10"), ("Bank", "20"), ("Total", "20")),
            1,
            id="a total adding only the last of the rows since a total",
        ),
        pytest.param(
            _sums(
                ("Authorised", ""),
                ("Equity shares", "300"),
                ("Issued", ""),
                ("Equity shares", "279"),
                ("Total", "279"),
            ),
            0,
            id="a heading opens a section of its own",
        ),
        pytest.param(
            _sums(("Cash", "10"), ("Bank", "20"), ("Loans", "-"), ("Total", "20")),
            1,
            id="a row of dashes is no heading",
        ),
        pytest.param(
            _sums(
                ("Cash", "10.4"),
                ("Bank", "20.4"),
                ("Sub–total", "30.9"),
                ("Loans", "5.0"),
                ("Total", "35.9"),
            ),
            0,
            id="a subtotal printed with an en dash",
        ),
        pytest.param(
            _sums(*((f"Item {i}", "0.25") for i in range(8)), ("Total", "2.03")),
            0,
            id="eight rounded items may miss by up to four units",
        ),
        pytest.param(
            _sums(*((f"Item {i}", "0.25") for i in range(8)), ("Total", "2.05")),
            1,
            id="but not by five",
        ),
        pytest.param(
            _sums(("Cash", "10"), ("Total", "11")),
            0,
            id="one item and its total each rounded: one unit",
        ),
        pytest.param(
            _sums(("Total income", "10"), ("Expenses", "4")),
            0,
            id="a Total with no figure above states no sum",
        ),
        pytest.param(
            _sums(
                ("Balance as at 1 April", "1,100"),
                ("Restated balance as at 1 April", "1 100"),
                ("Profit", "10"),
                ("Balance as at 31 March", "1 110"),
            ),
            0,
            id="a restated balance, thousands grouped by a space",
        ),
        pytest.param(
            _sums(
                ("Opening balance", "5"),
                ("Additions", "2"),
                ("Closing balance", "7"),
                ("Reserve B", "3"),
                ("Total", "10"),
            ),
            0,
            id="a closing balance stands for the rows it adds",
        ),
        pytest.param(
            _sums(
                ("Balance as at 1 April", "100"),
                ("Issue of shares", "4"),
                ("Dividend", "(3)"),
                ("Other transactions for the year", "1"),
                ("Balance as at 31 March", "101"),
            ),
            0,
            id="a row adding the rows since a total is an unnamed subtotal",
        ),
        pytest.param(
            _gold(
                _grid(
                    [
                        ["Particulars", "A", "B"],
                        ["Balance as at 1 April", "100", "50"],
                        ["Issue of shares", "4", "-"],
                        ["Dividend", "(3)", "(2)"],
                        ["Other transactions for the year", "1", "(2)"],
                        ["Balance as at 31 March", "101", "48"],
                    ]
                )
            ),
            0,
            id="an unnamed subtotal of one row in one column, of two in another",
        ),
        pytest.param(
            _sums(
                ("Canada", "1.06"),
                ("UK", "0.80"),
                ("US", "0.40"),
                ("Japan", "2.24"),
                ("Total", "4.50"),
            ),
            0,
            id="an unnamed subtotal adds exactly, not within rounding",
        ),
        pytest.param(
            _sums(
                ("Balance at the beginning of the year", "1,088.46"),
                ("Addition during the year", "312.63"),
                ("Deduction during the year", "108.86"),
                ("Balance at the end of the year", "1,292.23"),
            ),
            0,
            id="a deduction printed unsigned taken away",
        ),
        pytest.param(
            _gold(
                _grid(
                    [
                        ["Particulars", "Sl. No.", "2026"],
                        ["Revenue", "1", "100"],
                        ["Other income", "2", "10"],
                        ["Total income (1+2)", "3", "110"],
                        ["Expenses", "4", "60"],
                        ["Profit for the period (3-4)", "5", "50"],
                        ["Other comprehensive income", "6", "7"],
                        ["Total comprehensive income (5+6)", "7", "57"],
                    ]
                )
            ),
            0,
            id="totals naming the rows they add or take away",
        ),
        pytest.param(
            _gold(
                _grid(
                    [
                        ["Particulars", "Sr. No.", "2026"],
                        ["Revenue", "1", "100"],
                        ["Expenses", "2", "60"],
                        ["Profit (1-2)", "3", "50"],
                    ]
                )
            ),
            1,
            id="a total not adding the rows it names",
        ),
        pytest.param(
            _sums(
                ("Tax expense", "10"),
                ("Current tax", "7"),
                ("Deferred tax", "3"),
                ("Other", "5"),
                ("Total", "15"),
            ),
            0,
            id="rows adding exactly to the row above are its breakdown",
        ),
        pytest.param(
            _sums(
                ("Income", "100"),
                ("Expenses", "(60)"),
                ("Profit before tax", "40"),
                ("Current tax", "8"),
                ("Deferred tax", "2"),
                ("Total tax expense", "10"),
            ),
            0,
            id="a profit line closes the rows above it",
        ),
        pytest.param(
            _sums(
                ("Income", "100"),
                ("Expenses", "(50)"),
                ("Profit before tax", "40"),
                ("Current tax", "8"),
                ("Deferred tax", "2"),
                ("Total tax expense", "10"),
            ),
            0,
            id="a profit line closes the rows above it, adding them or not",
        ),
        pytest.param(
            _sums(
                ("Cash", "10"),
                ("Bank", "20"),
                ("Cash and bank", "30"),
                ("Loans", "5"),
                ("Total", "35"),
            ),
            0,
            id="an unnamed subtotal stands for the rows it adds",
        ),
        pytest.param(
            _sums(
                ("Balance as at 1 April", "100"),
                ("Profit for the year", "10"),
                ("Dividend", "(4)"),
                ("Balance as at 31 March", "106"),
            ),
            0,
            id="but is counted on in a balance",
        ),
        pytest.param(
            _gold(
                _grid(
                    [
                        ["Particulars", "Note No.", "2026"],
                        ["Cash", "3.1", "10"],
                        ["VI Tax", "3.27", ""],
                        ["Current tax", "", "4"],
                        ["Deferred tax", "", "1"],
                        ["IX Total tax expense", "", "5"],
                    ]
                )
            ),
            0,
            id="a note column is no amount, a leading mark no part of the name",
        ),
        pytest.param(
            _sums(
                ("i) Opening balance", "100"),
                ("ii) Additions", "20"),
                ("iii) Reductions", "30"),
                ("iv) Closing balance", "90"),
            ),
            0,
            id="reductions printed unsigned taken away",
        ),
        pytest.param(
            _sums(("Cash", "5"), ("Bank", "-"), ("Loans", "5"), ("Total", "10")),
            0,
            id="but not a row equal to one row and a dash",
        ),
        pytest.param(
            _sums(("Cash", "10<sup>*</sup>"), ("Bank", "20"), ("Total", "30")),
            0,
            id="a figure's raised mark aside",
        ),
        pytest.param(
            _sums(
                ("Balance as at 1 April", "100"),
                ("Adjustment", "5"),
                ("Adjusted balance as at 1 April", "105"),
                ("Profit", "10"),
                ("Balance as at 31 March", "115"),
            ),
            0,
            id="an adjusted balance carried forward",
        ),
        pytest.param(
            _sums(("Revenue", "100%"), ("Other income", "1.2%"), ("Total income", "101.2%")),
            0,
            id="percentages that are shares add up",
        ),
        pytest.param(
            _sums(("Male", "40%"), ("Female", "60%"), ("Total", "50%")),
            0,
            id="a percentage total between its rows is their average",
        ),
        pytest.param(
            _sums(("Male", "40%"), ("Female", "60%"), ("Total", "70%")),
            1,
            id="but one beyond them neither adds nor averages",
        ),
        pytest.param(
            _sums(("Male", "40"), ("Female", "60"), ("Total", "50")),
            1,
            id="nor is a total of amounts an average",
        ),
        pytest.param(
            _sums(
                ("Total Scope 1 emissions", "1,045"),
                ("Total Scope 1 emission intensity per rupee of turnover", "14.6"),
                ("Emissions ratio", "0.2"),
            ),
            0,
            id="a ratio row is neither summed nor a sum",
        ),
        pytest.param(
            _sums(("Difference as per books", "10"), ("Others", "5"), ("Total", "15")),
            0,
            id="as per is no ratio",
        ),
        pytest.param(
            _gold(
                _grid(
                    [
                        ["Category", "Total (A)", "Number (B)", "% (B/A)"],
                        ["Male", "10", "10", "100"],
                        ["Female", "10", "10", "100"],
                        ["Total", "20", "20", "100"],
                    ]
                )
            ),
            0,
            id="a column of ratios is not summed",
        ),
        pytest.param(
            _gold(
                _grid(
                    [
                        ["", "Item", "2026"],
                        ["1", "Cash", "10"],
                        ["2", "Bank", "5"],
                        ["3", "Loans", "1"],
                        ["20", "Total", "16"],
                    ]
                )
            ),
            0,
            id="serial numbers left of the labels are not summed",
        ),
        pytest.param(
            _gold(
                _grid(
                    [
                        ["Particulars", "", "2026"],
                        ["Sales", "1", "10"],
                        ["Other", "2", "5"],
                        ["Of which exports", "(a)", "2"],
                        ["Total", "5", "17"],
                    ]
                )
            ),
            0,
            id="a column numbering the rows is not summed",
        ),
        pytest.param(
            _sums(("Revenue:", ""), ("Cash", "10"), ("Bank", "20"), ("Total", "30")),
            0,
            id="a heading row prints no figure",
        ),
        pytest.param(
            _aoc1(*_AOC1_FIELDS), 0, id="an AOC-1 adding the liabilities below its assets"
        ),
        pytest.param(
            _aoc1(*_AOC1_FIELDS[:3], ("7. Total Liabilities", "1000.00")),
            1,
            id="an AOC-1 whose liabilities below do not complete its assets",
        ),
        pytest.param(
            _aoc1(*_AOC1_FIELDS, title="Part B: Associates"),
            1,
            id="the same rows under another title",
        ),
        pytest.param(
            _aoc1(("4. Equity", "88.00"), *_AOC1_FIELDS[1:]),
            1,
            id="an AOC-1 not printing the form's own labels",
        ),
        pytest.param(
            _aoc1(("4. Share Capital Suspense", "88.00"), *_AOC1_FIELDS[1:]),
            1,
            id="an AOC-1 label only starting as the form's does",
        ),
        pytest.param(
            _aoc1(*_AOC1_FIELDS[:3], ("Investments", "5.00"), _AOC1_FIELDS[3]),
            2,
            id="an AOC-1 with a row between its fields",
        ),
        pytest.param(_inventories("(4,883)"), 0, id="changes in inventories, opening less closing"),
        pytest.param(_inventories("(4,000)"), 1, id="changes in inventories not adding"),
        pytest.param(
            _inventories("(4,000)", title="27. Inventories"),
            0,
            id="the same rows under another title, a measure",
        ),
        pytest.param(
            _sums(
                ("Opening Balance", "88,137"),
                ("Addition during the year", "76"),
                ("Sale/Reduction during the year", "(9,145)"),
                ("Total (Loss)/Gain", "(52)"),
                ("Closing Balance", "79,016"),
            ),
            0,
            id="a line item named Total, as the closing total adds",
        ),
        pytest.param(
            _sums(
                ("Opening Balance", "88,137"),
                ("Addition during the year", "76"),
                ("Total (Loss)/Gain", "(52)"),
                ("Closing Balance", "79,016"),
            ),
            1,
            id="but not where the closing total does not add it either",
        ),
        pytest.param(
            _sums(
                ("Cash", "10"),
                ("Bank", "20"),
                ("Total", "25"),
                ("Closing:", ""),
                ("Closing Balance", "55"),
            ),
            1,
            id="nor where a heading parts it from the closing total",
        ),
        pytest.param(
            _sums(
                ("Plastic waste (A)", "12.49"),
                ("Other hazardous waste (B)", "203.77 (Used Transformer oil)"),
                ("Other waste (C)", "9,745.06 Breakup of above figure: Metal"),
                ("Total (A+B+C)", "9,961.32"),
            ),
            0,
            id="a figure printed before words",
        ),
        pytest.param(
            _sums(("Cash", "10"), ("Bank", "20"), ("Schedule", "5 (2)"), ("Total", "30")),
            0,
            id="but not one before a bracketed figure",
        ),
    ],
)
def test_totals(gold: Gold, found: int) -> None:
    findings = FILE_CHECKS["totals"](gold)
    assert len(findings) == found, findings


def test_forms_are_sorted_by_name_and_add_fields_they_print() -> None:
    assert [f.name for f in FORMS] == sorted(f.name for f in FORMS)
    for form in FORMS:
        fields = range(len(form.fields))
        parts = {i for _, i in form.parts}
        assert form.total in fields and form.total not in parts, form.name
        assert parts <= set(fields) and len(parts) >= 2, form.name
        assert all(sign in (1, -1) for sign, _ in form.parts), form.name


_NESTED = _gold(_grid([["Inner", "7"]], header=0))
_CONTINUED = replace(_gold(_grid(_SUMMED)), continued=((6, 0),))


@pytest.mark.parametrize(
    ("check", "gold", "lines", "inside", "found"),
    [
        pytest.param(
            "words", _gold(_grid(_SUMMED)), _SUMMED, (), 0, id="every word printed and held"
        ),
        pytest.param(
            "words",
            _gold(_grid(_SUMMED)),
            [*_SUMMED, ["Loans"]],
            (),
            1,
            id="a printed word not in the gold",
        ),
        pytest.param(
            "words",
            _gold(_grid([*_SUMMED, ["Loans", ""]])),
            _SUMMED,
            (),
            1,
            id="a gold word not printed",
        ),
        pytest.param(
            "words",
            _gold(_grid([["last-mile", "1"]], header=0)),
            [["● last\x02", "mile", "1"]],
            (),
            0,
            id="a soft hyphen joined, a bullet aside",
        ),
        pytest.param(
            "words",
            _gold(_grid([["tCO2e by co-employee", "1"]], header=0)),
            [["tCO", "by co-", "e", "2", "employee", "1"]],
            (),
            0,
            id="the same letters broken differently over lines",
        ),
        pytest.param(
            "words",
            _gold(_grid([["CO2 and CH4", "1"]], header=0)),
            [["CO and CH", "1"]],
            (),
            0,
            id="subscript digits the page does not carry",
        ),
        pytest.param(
            "words",
            _gold(_grid([["Non-controlling", "Total equity"]], header=0)),
            [["Non-Total controlling equity"]],
            (),
            0,
            id="a printed Total in a word broken over lines",
        ),
        pytest.param(
            "words",
            _gold(_grid([["Code 2", "1"]], header=0)),
            [["Code", "1"]],
            (),
            1,
            id="but a digit standing alone is no subscript",
        ),
        pytest.param(
            "words",
            _gold(_grid([["Operations", "1"]], header=0)),
            [["Ooerations", "1"]],
            (),
            2,
            id="a letter read differently",
        ),
        pytest.param(
            "words",
            _gold(_grid([["Cash", "10"], ["Total", "10"]], header=0)),
            [["Cash", "10"], ["10"]],
            (),
            0,
            id="a Total label the gold adds",
        ),
        pytest.param(
            "words",
            _gold(_grid(_SUMMED, title="Cash flows", notes=(Note("*", "Unaudited"),))),
            _SUMMED,
            (),
            1,
            id="a title in the box must print, a note need not",
        ),
        pytest.param(
            "words",
            _gold(_grid(_SUMMED, title="Cash flows"), outside=Outside(title=4)),
            _SUMMED,
            (),
            0,
            id="a title printed outside the box",
        ),
        pytest.param(
            "words",
            _gold(_grid(_SUMMED)),
            [*_SUMMED, ["Inner", "7"]],
            (_NESTED,),
            0,
            id="a nested table's words",
        ),
        pytest.param(
            "words", _CONTINUED, [*_SUMMED, *_SUMMED[:1]], (), 0, id="a header printed again"
        ),
        pytest.param(
            "words",
            _CONTINUED,
            [*_SUMMED, ["PARTICULARS", "2026"]],
            (),
            0,
            id="a header printed again in another case",
        ),
        pytest.param(
            "words",
            _gold(
                _grid(
                    [["Particulars", "March 31, 2026", "March 31, 2025"], ["Cash", "10", "8"]],
                    title="Cash as on March 31, 2026 and March 31, 2025",
                )
            ),
            [
                ["Cash as on March 31, 2026 and March 31, 2025"],
                ["Particulars"],
                ["Cash", "10", "8"],
            ],
            (),
            0,
            id="a header of years the title prints, a column split by year",
        ),
        pytest.param(
            "figures",
            _gold(
                _grid(
                    [["Particulars", "March 31, 2026", "March 31, 2025"], ["Cash", "10", "8"]],
                    title="Cash as on March 31, 2026 and March 31, 2025",
                )
            ),
            [
                ["Cash as on March 31, 2026 and March 31, 2025"],
                ["Particulars"],
                ["Cash", "10", "8"],
            ],
            (),
            0,
            id="its years not counted as figures missing",
        ),
        pytest.param(
            "words",
            _gold(
                _grid(
                    [["Particulars", "March 31, 2026"], ["Cash", "10"]],
                    title="Cash as on March 31, 2026",
                )
            ),
            [["Cash as on March 31, 2026"], ["Particulars", "March 31, 2026"], ["Cash", "10"]],
            (),
            0,
            id="a header the title prints, printed in the box as well",
        ),
        pytest.param(
            "words",
            _gold(
                _grid(
                    [["Particulars", "March 31, 2026", "March 31, 2024"], ["Cash", "10", "8"]],
                    title="Cash as on March 31, 2026 and March 31, 2025",
                )
            ),
            [
                ["Cash as on March 31, 2026 and March 31, 2025"],
                ["Particulars"],
                ["Cash", "10", "8"],
            ],
            (),
            1,
            id="but a header the title does not print must print",
        ),
        pytest.param(
            "words",
            replace(_CONTINUED, grid=_grid([["Other", "other"], *_SUMMED[1:]])),
            [["Other", "other"], *_SUMMED[1:], ["Other", "other"]],
            (),
            0,
            id="a header printing one word in two cases, printed again",
        ),
        pytest.param(
            "words",
            replace(_CONTINUED, grid=_grid([["Non-controlling interest", "2026"], *_SUMMED[1:]])),
            [
                ["Non-controlling interest", "2026"],
                *_SUMMED[1:],
                ["Non-", "2026"],
                ["controlling"],
                ["interest"],
            ],
            (),
            0,
            id="a header printed again, broken over lines differently",
        ),
        pytest.param(
            "words",
            _gold(_grid([["Non-controlling interest", "2026"], *_SUMMED[1:]])),
            [
                ["Non-controlling interest", "2026"],
                *_SUMMED[1:],
                ["Non-", "2026"],
                ["controlling"],
                ["interest"],
            ],
            (),
            1,
            id="but not in a table printed in one box",
        ),
        pytest.param(
            "words",
            replace(_CONTINUED, grid=_grid(_SUMMED, unit="(₹ crore)")),
            [["(₹ crore)"], *_SUMMED, ["(₹ crore)"], *_SUMMED[:1]],
            (),
            0,
            id="a unit printed again over a later box",
        ),
        pytest.param(
            "words",
            replace(_CONTINUED, grid=_grid(_SUMMED, title="Table 5 Cash")),
            [["Table 5 Cash"], *_SUMMED, ["Table 5"], *_SUMMED[:1]],
            (),
            0,
            id="a title's tag printed again over a later box",
        ),
        pytest.param(
            "words",
            _gold(_grid([["Particulars", "2026"], ["CASH", "10"]])),
            [["Particulars", "2026"], ["Cash", "10"]],
            (),
            2,
            id="but a body word in another case",
        ),
        pytest.param(
            "figures",
            _gold(_grid([["Shares Non-Participating", "500"]], header=0)),
            [["Shares Non\x02", "500"], ["Participating"]],
            (),
            0,
            id="a soft hyphen before a figure on its line",
        ),
        pytest.param(
            "words",
            _gold(_grid([["Shares Non-Participating", "500"]], header=0)),
            [["Shares Non\x02", "500"], ["Participating"]],
            (),
            0,
            id="a soft hyphen's word read on after a figure",
        ),
        pytest.param(
            "words", _gold(_grid(_SUMMED)), _SUMMED[1:], (), 0, id="a header carried from above"
        ),
        pytest.param(
            "words",
            _gold(
                _grid(
                    [["Cash", "10"], ["9. Investments", ""], ["Bonds", "5"]],
                    header=1,
                    title="9. Investments",
                )
            ),
            [["Cash 10"], ["9. Investments"], ["Bonds 5"]],
            (),
            0,
            id="a title printed once, kept as a section row too",
        ),
        pytest.param(
            "words",
            _gold(
                _grid(
                    [["", "", "2026"], ["9.", "Investments", ""], ["", "Bonds", "5"]],
                    title="9. Investments",
                )
            ),
            [["2026"], ["9. Investments"], ["Bonds 5"]],
            (),
            0,
            id="a title kept as a section row over two cells",
        ),
        pytest.param(
            "words",
            _gold(_grid([["Add / (Less)", "5"], ["Total", "5"]], header=0)),
            [["Add/(Less) 5"], ["5"]],
            (),
            0,
            id="spacing differences beside an added Total label",
        ),
        pytest.param(
            "words",
            _gold(
                _grid(
                    [["", "2026 (₹ crore)"], ["Cash", "10"]],
                    title="Spend (₹ crore)",
                    unit="(₹ crore)",
                )
            ),
            [["Spend (₹ crore)"], ["2026 (₹ crore)"], ["Cash 10"]],
            (),
            0,
            id="a unit printed in a header cell and the title",
        ),
        pytest.param(
            "words",
            _gold(_grid([["", "2026"], ["Cash", "10"]], unit="(₹ crore)")),
            [["2026"], ["Cash 10"]],
            (),
            1,
            id="but a unit no cell holds must print",
        ),
        pytest.param(
            "words",
            _gold(_grid(_SUMMED)),
            [["Particulars"], *_SUMMED[1:]],
            (),
            1,
            id="but not one printed in part",
        ),
        pytest.param(
            "figures", _gold(_grid(_SUMMED)), _SUMMED[1:], (), 0, id="a header's years carried"
        ),
        pytest.param(
            "figures", _gold(_grid(_SUMMED)), _SUMMED, (), 0, id="every figure printed and held"
        ),
        pytest.param(
            "figures",
            _gold(_grid([["Cash", "10"]], header=0)),
            [["Cash", "(10)"]],
            (),
            2,
            id="a sign flipped",
        ),
        pytest.param(
            "figures",
            _gold(_grid(_SUMMED)),
            [*_SUMMED, ["Inner", "7"]],
            (_NESTED,),
            0,
            id="a nested table's figures",
        ),
        pytest.param(
            "figures",
            _CONTINUED,
            [*_SUMMED, *_SUMMED[:1]],
            (),
            0,
            id="a header's years printed again",
        ),
        pytest.param(
            "figures",
            _gold(_grid([["tCO2e", "4,489.05<sup>*</sup>"], ["Pune-411001", "1st"]], header=0)),
            [["tCO", "2", "e", "4,489.05<sup>*</sup>"], ["Pune-", "411001"], ["1", "st"]],
            (),
            0,
            id="figures inside words on either side, a raised mark aside",
        ),
        pytest.param(
            "figures",
            _gold(_grid([["Add", "(6.04)", "34.29"]], header=0)),
            [["Add", "(6.04)34.29"]],
            (),
            0,
            id="figures printed stuck together",
        ),
        pytest.param(
            "figures",
            _gold(_grid([["Dividend<sup>(3)</sup>", "8,679.12<sup>2</sup>"]], header=0)),
            [["Dividend (3)", "8,679.12<sup>2</sup>"]],
            (),
            0,
            id="raised marks apart from their figures on both sides",
        ),
        pytest.param(
            "figures",
            _gold(_grid([["As at 31 March", "2025<sup>1</sup>", "1.80%<sup>(6)</sup>"]], header=0)),
            [["As at 3<sup>1</sup> March", "20251", "1.80%(<sup>6</sup>)"]],
            (),
            0,
            id="raised marks the page reads glued or misplaced",
        ),
        pytest.param(
            "figures",
            _gold(_grid([["As at 31 March", "2025<sup>1</sup>"]], header=0)),
            [["As at 31 March", "2026<sup>1</sup>"]],
            (),
            2,
            id="but no reading of the marks mends a wrong figure",
        ),
        pytest.param(
            "figures",
            _gold(_grid([["Pune-411001", "7"]], header=0)),
            [["Pune-", "411002", "7"]],
            (),
            1,
            id="a figure inside a word read differently",
        ),
        pytest.param(
            "marks",
            _gold(_grid([["Cash<sup>*</sup>", "10"]], header=0)),
            [["Cash*", "10"]],
            (),
            0,
            id="a printed mark in its place",
        ),
        pytest.param(
            "marks",
            _gold(_grid([["Cash", "10"]], header=0)),
            [["Cash*", "10"]],
            (),
            1,
            id="a printed mark the gold leaves out",
        ),
        pytest.param(
            "marks",
            _gold(_grid([["Cash<sup>#</sup>", "10"]], header=0)),
            [["Cash", "10"]],
            (),
            1,
            id="a gold mark not printed",
        ),
        pytest.param(
            "marks",
            _gold(_grid([["Loans<sup>3</sup>", "73<sup>(4)</sup>"]], header=0)),
            [["Loans3", "73(4)"]],
            (),
            0,
            id="gold marks the page prints unraised on their words",
        ),
        pytest.param(
            "marks",
            _gold(_grid([["Loans<sup>3</sup>", "73"]], header=0)),
            [["Loans", "73 3"]],
            (),
            1,
            id="but not a mark printed off its word",
        ),
        pytest.param(
            "marks",
            _gold(_grid([["Other currencies<sup>(1)</sup>", "Total"]], header=0)),
            [["Other (1) Total"], ["currencies"]],
            (),
            0,
            id="a bracketed mark a wrapped heading prints off its word",
        ),
        pytest.param(
            "words",
            _gold(_grid([["Cash", "10"]], header=0)),
            [["Cash 10"], ["(₹ crore)"], ["Fees 0.00*"], ["* denotes less"]],
            (
                _gold(
                    _grid(
                        [["Fees", "0.00*"]],
                        header=0,
                        unit="(₹ crore)",
                        notes=(Note("*", "denotes less"),),
                    )
                ),
            ),
            0,
            id="the unit and notes of a table printed in the same box",
        ),
        pytest.param(
            "words",
            _gold(_grid([["Cash<sup>a</sup>", "10"]], header=0)),
            [["Cash 10"]],
            (),
            0,
            id="a raised mark the page does not print",
        ),
        pytest.param(
            "marks",
            _gold(_grid([["Cash", "10"]], header=0)),
            [["Cash", "10"], ["Fees", "0.00*"], ["* denotes less than 50,000"]],
            (
                _gold(
                    _grid(
                        [["Fees", "0.00*"]],
                        header=0,
                        notes=(Note("*", "denotes less than 50,000"),),
                    )
                ),
            ),
            0,
            id="marks of a table printed in the same box, and its note",
        ),
        pytest.param(
            "marks",
            _gold(_grid([["DP ID IN300***", "1"]], header=0)),
            [["DP ID IN300***", "1"]],
            (),
            0,
            id="a run of three is no mark",
        ),
        pytest.param(
            "order",
            _gold(_grid([["Particulars", "2026"], ["Receivables", "1"], ["Inventories", "2"]])),
            [["Particulars", "2026"], ["Receivables", "1"], ["Inventories", "2"]],
            (),
            0,
            id="rows in printed order",
        ),
        pytest.param(
            "order",
            _gold(_grid([["Particulars", "2026"], ["Inventories", "2"], ["Receivables", "1"]])),
            [["Particulars", "2026"], ["Receivables", "1"], ["Inventories", "2"]],
            (),
            1,
            id="a row printed before the one above it",
        ),
        pytest.param(
            "order",
            _gold(
                _grid(
                    [
                        ["Lender", "Category", "Amount"],
                        ["KfW Development Bank", "Solar Projects", "1"],
                        ["", "Affordable housing", "2"],
                        ["", "Microfinance loans", "3"],
                    ]
                )
            ),
            [
                ["Lender Category Amount"],
                ["Solar Projects 1"],
                ["Affordable housing 2"],
                ["KfW Development Bank Microfinance loans 3"],
            ],
            (),
            0,
            id="a group's label printed centred beside its rows",
        ),
    ],
)
def test_page_checks(
    check: str, gold: Gold, lines: list[list[str]], inside: tuple[Gold, ...], found: int
) -> None:
    printed = Printed(tuple(" ".join(line) for line in lines))
    findings = PAGE_CHECKS[check](gold, printed, inside)
    assert len(findings) == found, findings


_OUTSIDE = _gold(_grid(_SUMMED, title="Investments. Details are below:"), outside=Outside(title=4))


@pytest.mark.parametrize(
    ("pages", "found"),
    [
        pytest.param({4: "Investments. Details are below:"}, 0, id="on the page named"),
        pytest.param({4: "Investments.", 5: "Details are below:"}, 0, id="over two pages"),
        pytest.param({4: "Investments Details are below:"}, 0, id="a heading printed with no stop"),
        pytest.param(
            {4: "Investments. Details are be \x02 low:"}, 0, id="a word broken over lines"
        ),
        pytest.param({4: "Investments."}, 1, id="a sentence printed nowhere"),
        pytest.param(
            {3: "Investments. Details are below:"}, 2, id="on a page before the one named"
        ),
    ],
)
def test_outside_title_prints_from_the_page_named(pages: dict[int, str], found: int) -> None:
    findings = PAGE_CHECKS["outside"](_OUTSIDE, Printed((), pages), ())
    assert len(findings) == found, findings


def test_an_accepted_finding_is_left_out_and_only_that_one(monkeypatch: pytest.MonkeyPatch) -> None:
    wrong = _sums(("Cash", "10"), ("Total", "12"), ("Bank", "5"), ("Total", "7"))
    assert [f.where for f in file_findings([wrong])] == ["row 2 col 1", "row 4 col 1"]
    monkeypatch.setitem(ACCEPTED, (wrong.key, "totals", "row 2 col 1"), "a line named Total")
    assert [f.where for f in file_findings([wrong])] == ["row 4 col 1"]
    loose = _gold(_grid(_SUMMED))
    printed = Printed(tuple(" ".join(r) for r in [*_SUMMED, ["Loans"]]))
    [found] = page_findings(loose, printed)
    monkeypatch.setitem(ACCEPTED, (loose.key, "words", found.where), "printed beside the box")
    assert page_findings(loose, printed) == []


_WHY = "OCR misspellings"


@pytest.mark.parametrize(
    ("hold", "checks"),
    [
        pytest.param((), ["figures", "outside", "words"], id="a table checked in full"),
        pytest.param((("words", _WHY),), ["figures", "outside"], id="held out of one check"),
        pytest.param(
            (("figures", _WHY), ("words", _WHY)), ["outside"], id="held out of two, the rest run"
        ),
    ],
)
def test_a_table_on_hold_skips_only_the_checks_it_is_held_out_of(
    hold: tuple[tuple[str, str], ...], checks: list[str]
) -> None:
    gold = replace(_OUTSIDE, hold=hold)
    lines = [" ".join(c.text for c in gold.grid.cells), "Loans 99"]
    printed = Printed(tuple(lines), {})  # the page naming the title not printing it
    found = sorted({f.check for f in page_findings(gold, printed)})
    assert found == checks, found
    assert {f.check for f in page_findings(gold, printed, every=True)} >= {c for c, _ in hold}


@pytest.mark.parametrize(
    ("hold", "found"),
    [
        pytest.param((), ["totals"], id="a file check run"),
        pytest.param((("totals", "a measure named Total"),), [], id="a file check held out of"),
    ],
)
def test_a_file_check_a_table_is_held_out_of_is_left_out(
    hold: tuple[tuple[str, str], ...], found: list[str]
) -> None:
    wrong = replace(_sums(("Cash", "10"), ("Total", "12")), hold=hold)
    assert [f.check for f in file_findings([wrong])] == found
    assert [f.check for f in file_findings([wrong], every=True)] == ["totals"]


@pytest.mark.parametrize(
    ("hold", "stale"),
    [
        pytest.param((("words", _WHY),), [], id="a hold a finding still needs"),
        pytest.param(
            (("figures", _WHY),),
            ["figures on hold (OCR misspellings), but it passes"],
            id="a hold on a check the table passes",
        ),
        pytest.param(
            (("wrods", _WHY),),
            ["wrods on hold (OCR misspellings), but no check of that name"],
            id="a hold on no such check",
        ),
    ],
)
def test_a_hold_no_finding_needs_is_stale(
    hold: tuple[tuple[str, str], ...], stale: list[str]
) -> None:
    gold = replace(_gold(_grid(_SUMMED)), hold=hold)
    findings = [Finding(gold.key, "words", "printed, not in gold: (1) Loans")]
    assert [f.detail for f in stale_holds([gold], findings)] == stale


def test_every_hold_on_disk_names_a_check_and_why() -> None:
    for g in read_gold():
        for check, why in g.hold:
            assert check in CHECKS and why.strip(), (g.key, check, why)


def test_an_acceptance_no_finding_matches_is_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    loose = _gold(_grid(_SUMMED))
    printed = Printed(tuple(" ".join(r) for r in [*_SUMMED, ["Loans"]]))
    [found] = page_findings(loose, printed, every=True)
    only = {
        (loose.key, "words", found.where): "printed beside the box",
        (loose.key, "marks", "marks only in gold"): "no longer found",
    }
    monkeypatch.setattr(gold_checks, "ACCEPTED", only)
    stale = stale_acceptances([found], ["words", "marks"])
    assert [f.detail for f in stale] == ["marks marks only in gold: accepted, but no longer found"]
    assert stale_acceptances([found], ["words"]) == []


def test_a_row_accepted_covers_its_every_column(monkeypatch: pytest.MonkeyPatch) -> None:
    wrong = _gold(_grid([["Particulars", "A", "B"], ["Cash", "10", "20"], ["Total", "12", "22"]]))
    assert [f.where for f in file_findings([wrong])] == ["row 2 col 1", "row 2 col 2"]
    monkeypatch.setitem(ACCEPTED, (wrong.key, "totals", "row 2"), "a measure, not a sum")
    assert file_findings([wrong]) == []


def test_the_accepted_findings_are_sorted_by_table_and_say_why() -> None:
    assert list(ACCEPTED) == sorted(ACCEPTED)
    assert all(why.strip() for why in ACCEPTED.values())
    assert {check for _, check, _ in ACCEPTED} <= {*FILE_CHECKS, *PAGE_CHECKS, "box"}


def test_the_gold_on_disk_passes_the_file_checks() -> None:
    golds = [g for g in read_gold() if g.grid.cells]
    findings = file_findings(golds)
    assert findings == [], "\n".join(f"{f.key} {f.check}: {f.detail}" for f in findings)


def test_every_accepted_file_finding_still_holds() -> None:
    golds = {g.key: g for g in read_gold() if g.grid.cells}
    found = {
        (key, check, Finding(key, check, d).where)
        for key, g in golds.items()
        for check, run in FILE_CHECKS.items()
        for d in run(g)
    }
    rows = {(key, check, where.split(" col ")[0]) for key, check, where in found}
    stale = [a for a in ACCEPTED if a[1] in FILE_CHECKS and a not in found | rows]
    assert stale == [], "accepted findings no check makes any more"


def test_a_finding_names_its_table_check_and_place() -> None:
    wrong = _sums(("Cash", "10"), ("Total", "12"))
    [finding] = file_findings([wrong])
    assert (finding.key, finding.check, finding.where) == (wrong.key, "totals", "row 2 col 1")
