"""Column lines left out by decision (`columns.DOCLING_DEPARTURES`): recorded by the reader and not
counted against Docling."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf.pages import read_words
from cltrplusf.tables import Cell, read_table
from cltrplusf.tables.columns import DOCLING_DEPARTURES, docling_departed, docling_disagrees
from cltrplusf.tables.model import Departure, Extent
from cltrplusf.testing import printed_pdf


def test_the_registry_is_sorted_and_says_what_each_decision_is() -> None:
    assert list(DOCLING_DEPARTURES) == sorted(DOCLING_DEPARTURES)
    assert all(text.strip() for text in DOCLING_DEPARTURES.values()), DOCLING_DEPARTURES


def _cell(col: int, left: float, right: float) -> Cell:
    return Cell("x", 0, col, 1, col + 1, (left, 0.0, right, 10.0))


_SERIAL_DOCLING = [_cell(0, 50, 58), _cell(1, 70, 110), _cell(2, 225, 250)]
_OURS: list[Extent] = [(40.0, 172.5), (172.5, 300.0)]
_JOINED = Departure("serial-unheaded", 64.0)


@pytest.mark.parametrize(
    ("cells", "departures", "departed", "disagrees"),
    [
        pytest.param(
            _SERIAL_DOCLING, [], 0, True, id="no departure: Docling's extra column counts"
        ),
        pytest.param(
            _SERIAL_DOCLING, [_JOINED], 1, False, id="a departure between Docling's columns"
        ),
        pytest.param(
            _SERIAL_DOCLING,
            [Departure("serial-unheaded", 160.0)],
            1,
            False,
            id="anywhere in the gap between them",
        ),
        pytest.param(
            _SERIAL_DOCLING,
            [Departure("serial-unheaded", 54.0)],
            0,
            True,
            id="a departure inside a Docling column explains nothing",
        ),
        pytest.param(
            [_cell(0, 50, 110), _cell(1, 225, 250)],
            [_JOINED],
            0,
            False,
            id="Docling drawing no line there: nothing to explain",
        ),
        pytest.param([], [_JOINED], 0, False, id="Docling found no columns: no claim"),
    ],
)
def test_departures_explain_doclings_lines(
    cells: list[Cell], departures: list[Departure], departed: int, disagrees: bool
) -> None:
    assert docling_departed(cells, departures) == departed
    assert docling_disagrees(_OURS, cells, departures) is disagrees


def _printed(head: list[tuple[float, str]], values: list[str]) -> list[tuple[float, float, str]]:
    """A header line, then six body lines: a serial number at 55, a label at 75, a value at 200."""
    out = [(x, 700.0, text) for x, text in head]
    for k, value in enumerate(values):
        y = 685.0 - 15 * k
        out += [(55.0, y, f"{k + 1}."), (75.0, y, f"Item {chr(65 + k)}"), (200.0, y, value)]
    return out


_FIGURES = ["1,234", "2,345", "3,456", "4,567", "5,678", "6,789"]
_WORDS = ["Directors", "Officers", "Auditors", "Members", "Trustees", "Agents"]


@pytest.mark.parametrize(
    ("head", "values", "kind", "names"),
    [
        pytest.param(
            [(75.0, "Particulars"), (200.0, "2025")],
            _FIGURES,
            "figures",
            ["serial-unheaded"],
            id="a table of figures joining its serials records it",
        ),
        pytest.param(
            [(75.0, "Policy"), (200.0, "Applies")],
            _WORDS,
            "text",
            ["serial-unheaded"],
            id="a table of text joining its serials records it",
        ),
        pytest.param(
            [(75.0, "Particulars"), (200.0, "2025")],
            [*_FIGURES[:2], *_WORDS[2:]],
            "text",
            ["serial-unheaded"],
            id="a table of figures read again as text keeps its departures",
        ),
        pytest.param(
            [(55.0, "S.No."), (75.0, "Particulars"), (200.0, "2025")],
            _FIGURES,
            "figures",
            [],
            id="serials under their own heading are no departure",
        ),
    ],
)
def test_read_table_records_its_departures(
    tmp_path: Path, head: list[tuple[float, str]], values: list[str], kind: str, names: list[str]
) -> None:
    printed = _printed(head, values)
    words = read_words(printed_pdf(tmp_path / "p.pdf", printed), [1])[1]
    table = read_table(1, (50, 80, 320, 200), [], words)
    assert table is not None and table.kind == kind, table and table.kind
    assert [d.name for d in table.departures] == names, table.departures
    assert all(d.name in DOCLING_DEPARTURES for d in table.departures)
