"""Section search over a table printed into a PDF and read by Docling's fake, with fake models."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest
from docling_core.types.doc.document import DoclingDocument

from cltrplusf import preparse, tables
from cltrplusf.chunk import Document, Inventory, by_element
from cltrplusf.hits import Hit
from cltrplusf.rank import Scope
from cltrplusf.rendering import assembled, elements_of
from cltrplusf.sections import (
    Section,
    SectionIndex,
    SectionRow,
    build_sections,
    cached_reading,
    paired,
    row_home,
    section_search,
)
from cltrplusf.testing import (
    BagOfWordsEmbedder,
    Grid,
    Heading,
    KeywordReranker,
    docling,
    printed_pdf,
)

_ROWS = (
    ("Particulars", "2025", "2024"),
    ("Secured:", "", ""),
    ("Term loans", "1,000", "900"),
    ("Debentures", "500", "400"),
    ("Unsecured:", "", ""),
    ("Deposits", "300", "200"),
    ("Commercial paper", "100", "50"),
    ("Total", "1,900", "1,550"),
)
_TOP = ("Particulars", "Secured:", "Unsecured:", "Total")  # printed at the left edge, rows indented


def _printed() -> list[tuple[float, float, str]]:
    out: list[tuple[float, float, str]] = []
    for i, (label, now, then) in enumerate(_ROWS):
        y = 700 - 15 * i
        out.append((55 if label in _TOP else 70, y, label))
        if now:
            out += [(150, y, now), (230, y, then)]
    return out


def _parsed(rows: tuple[tuple[str, ...], ...] = _ROWS) -> DoclingDocument:
    grid = Grid(rows=rows, header_rows=1, box=(50, 580, 300, 712))
    return docling([[Heading("15. Borrowings"), grid]])


@dataclass
class Report:
    path: Path
    parsed: DoclingDocument
    document: Document


@pytest.fixture
def report(tmp_path: Path) -> Report:
    path = printed_pdf(tmp_path / "R-FY25.pdf", _printed())
    parsed = _parsed()
    return Report(path, parsed, assembled("R-FY25", elements_of(parsed), source=str(path)))


def _sections(report: Report, max_chars: int = 2000) -> tuple[Inventory, list[Section]]:
    chunks = Inventory.build("t", [report.document], by_element(max_chars=max_chars))
    pairs, _ = paired(
        report.document, report.parsed, tables.read_items(report.path, report.parsed), printed={}
    )
    return chunks, build_sections(report.document, chunks, pairs)


def test_each_innermost_section_and_the_top_levels_own_rows_is_a_section(report: Report) -> None:
    _, found = _sections(report)
    assert [(s.index, s.path, [r.label for r in s.rows], s.checked) for s in found] == [
        ("1", ("15. Borrowings", "Secured:"), ["Term loans", "Debentures"], "layout"),
        ("2", ("15. Borrowings", "Unsecured:"), ["Deposits", "Commercial paper"], "layout"),
        ("", ("15. Borrowings",), ["Total"], None),
    ]
    secured = found[0]
    assert secured.key == "15. Borrowings › Secured: · 2025, 2024"
    assert secured.rows[0].key == "15. Borrowings › Secured: › Term loans · 2025, 2024"
    assert secured.rows[0].cells == {0: "Term loans", 1: "1,000", 2: "900"}
    assert (secured.id, secured.doc_id, secured.page) == ("R-FY25#s00000", "R-FY25", 1)


def test_a_row_points_at_the_piece_of_a_split_table_that_prints_it(report: Report) -> None:
    chunks, found = _sections(report, max_chars=120)
    pieces = [c for c in chunks.chunks if c.text.startswith("[Table")]
    assert len(pieces) > 1
    for section in found:
        for row in section.rows:
            text = chunks.by_id[row.chunk_id].text
            assert all(cell in text for cell in row.cells.values()), (row.label, text)
    assert {r.chunk_id for s in found for r in s.rows} != {pieces[0].id}


@pytest.mark.parametrize(
    ("cells", "label", "home"),
    [
        pytest.param({0: "Deposits", 1: "300"}, "Deposits", 1, id="the piece printing every cell"),
        pytest.param({0: "Deposits", 1: "999"}, "Deposits", 1, id="else the piece with its label"),
        pytest.param({0: "Nowhere", 1: "999"}, "Nowhere", 0, id="else the table's first piece"),
        pytest.param({1: "999"}, "", 0, id="an unlabelled row printed nowhere"),
    ],
)
def test_a_rows_home(report: Report, cells: dict[int, str], label: str, home: int) -> None:
    from cltrplusf.chunk import Chunk

    pieces = [Chunk("a", "Term loans 1,000", "R", 0, 0), Chunk("b", "Deposits 300", "R", 1, 0)]
    row = tables.Row(label, cells, {}, 0.0, False, [])
    assert row_home(row, pieces, ["term loans 1,000", "deposits 300"]) == pieces[home].id


def test_an_unlabelled_row_is_keyed_as_its_sections_total(report: Report) -> None:
    chunks, found = _sections(report)
    pairs, _ = paired(
        report.document, report.parsed, tables.read_items(report.path, report.parsed), printed={}
    )
    table = pairs[0][1]
    table.root.children[-1].label = ""
    [*_, top] = build_sections(report.document, chunks, pairs)
    assert top.rows[-1].key == "15. Borrowings › total · 2025, 2024"


def test_a_table_docling_did_not_print_or_read_is_skipped_and_counted(report: Report) -> None:
    reading = tables.read_items(report.path, report.parsed)
    assert paired(report.document, report.parsed, [[]], printed={})[1] == 1
    other = _parsed((("Other", "1"),))
    assert paired(report.document, other, reading, printed={})[1] == 1
    pairs, skipped = paired(report.document, report.parsed, reading, printed={})
    assert (len(pairs), skipped) == (1, 0)


def test_a_table_no_chunk_prints_has_no_sections(report: Report) -> None:
    pairs, _ = paired(
        report.document, report.parsed, tables.read_items(report.path, report.parsed), printed={}
    )
    empty = Inventory("t", (), {})
    assert build_sections(report.document, empty, pairs) == []


def _row(key: str, chunk: str) -> SectionRow:
    return SectionRow(key, {0: key}, chunk, key)


def _section(n: int, key: str, *rows: SectionRow) -> Section:
    return Section(f"R#s{n}", "R", 1, ("T", key), "", (), None, rows, key)


@dataclass
class FakeRanker:
    """Hands back these chunk ids in this order, and records each call's k and scope."""

    order: Sequence[str]
    calls: list[tuple[int, Scope]] = field(default_factory=list[tuple[int, Scope]])

    def rank(self, query: str, k: int = 5, *, doc_id: Scope = None) -> list[Hit]:
        self.calls.append((k, doc_id))
        return [Hit(chunk, 1.0) for chunk in self.order[:k]]


A = _section(0, "Secured", _row("secured term loans", "c1"), _row("secured debentures", "c2"))
B = _section(1, "Unsecured", _row("unsecured deposits", "c3"), _row("unsecured paper", "c1"))
ROWS_IN = {
    "c1": [(A.rows[0], A), (B.rows[1], B)],
    "c2": [(A.rows[1], A)],
    "c3": [(B.rows[0], B)],
}


def _index(order: Sequence[str], chunks: int = 2) -> SectionIndex:
    sections = {s.id: s for s in (A, B)}
    return SectionIndex(sections, ROWS_IN, FakeRanker(order), KeywordReranker(), chunks=chunks)


def test_rows_come_only_from_the_chunks_the_first_stage_found() -> None:
    hits = _index(["c1", "c2", "c3"]).search("unsecured deposits", k=10)
    assert [h.row.label for h in hits] == [
        "unsecured paper",
        "secured term loans",
        "secured debentures",
    ]


def test_rows_are_ordered_by_the_reranker_ties_in_the_first_stages_order() -> None:
    hits = _index(["c3", "c1"]).search("paper deposits", k=3)
    assert [(h.row.label, h.score) for h in hits] == [
        ("unsecured deposits", 1.0),
        ("unsecured paper", 1.0),
        ("secured term loans", 0.0),
    ]


def test_a_hit_carries_its_section_and_chunk() -> None:
    [hit] = _index(["c3"]).search("deposits", k=1)
    assert (hit.section, hit.row.chunk_id, hit.section.path) == (B, "c3", ("T", "Unsecured"))


def test_the_first_stage_is_asked_for_its_chunks_in_the_report_scope() -> None:
    index = _index(["c1"], chunks=4)
    index.search("q", doc_id="R")
    assert isinstance(index.base, FakeRanker) and index.base.calls == [(4, "R")]


def test_chunks_printing_no_row_return_nothing_without_the_reranker() -> None:
    index = _index(["prose"])
    assert index.search("q") == []
    assert isinstance(index.reranker, KeywordReranker) and index.reranker.seen == []


def test_section_search_builds_the_index_from_the_cached_reading(report: Report) -> None:
    chunks, index = section_search(
        "t",
        [report.document],
        cache=False,
        embedder=BagOfWordsEmbedder(),
        reranker=KeywordReranker(),
        reading=lambda path, doc_id: report.parsed,
    )
    [hit, *_] = index.search("unsecured deposits", doc_id="R-FY25")
    assert hit.row.label == "Deposits" and hit.section.path[-1] == "Unsecured:"
    assert hit.row.chunk_id in chunks.by_id and index.skipped == 0
    assert sum(len(rows) for rows in index.rows_in.values()) == 5


def test_section_search_refuses_a_report_never_parsed(report: Report) -> None:
    with pytest.raises(ValueError, match="no cached Docling reading"):
        section_search(
            "t",
            [report.document],
            cache=False,
            embedder=BagOfWordsEmbedder(),
            reranker=KeywordReranker(),
            reading=lambda path, doc_id: None,
        )


def test_cached_reading_loads_a_parse_and_never_parses(report: Report, tmp_path: Path) -> None:
    from cltrplusf.corpus import parse_file

    assert cached_reading(report.path, "R-FY25", tmp_path) is None
    report.parsed.save_as_json(parse_file(report.path, "R-FY25", tmp_path))
    loaded = cached_reading(report.path, "R-FY25", tmp_path)
    assert loaded is not None and len(loaded.tables) == 1


def test_a_document_keeps_its_own_ids(report: Report) -> None:
    other = replace(report.document, doc_id="S-FY25")
    _, found = _sections(Report(report.path, report.parsed, other))
    assert {s.doc_id for s in found} == {"S-FY25"} and found[0].id == "S-FY25#s00000"


def test_two_tables_printing_the_same_rows_each_take_their_own_reading(report: Report) -> None:
    grid = Grid(rows=_ROWS, header_rows=1, box=(50, 580, 300, 712))
    parsed = docling([[Heading("15. Borrowings"), grid], [Heading("16. Borrowings"), grid]])
    document = assembled("R-FY25", elements_of(parsed), source=str(report.path))
    [first] = tables.read_tables(report.path, report.parsed)
    pairs, _ = paired(document, parsed, [[first], [replace(first, page=2)]], printed={})
    assert [reading.page for _, reading in pairs] == [1, 2]


def test_each_table_a_box_holds_is_paired_with_the_table_docling_read(report: Report) -> None:
    [first] = tables.read_tables(report.path, report.parsed)
    held = [[first, replace(first, title="Below")]]
    pairs, skipped = paired(report.document, report.parsed, held, printed={})
    assert ([reading.title for _, reading in pairs], skipped) == ([first.title, "Below"], 0)
    assert pairs[0][0] is pairs[1][0]


def test_a_table_under_no_heading_is_titled_by_its_page(report: Report) -> None:
    parsed = docling([[Grid(rows=_ROWS, header_rows=1, box=(50, 580, 300, 712))]])
    document = assembled("R-FY25", elements_of(parsed), source=str(report.path))
    chunks = Inventory.build("t", [document], by_element())
    pairs, _ = paired(document, parsed, tables.read_items(report.path, parsed), printed={})
    assert build_sections(document, chunks, pairs)[0].path[0] == "Table p.1"


def test_search_returns_at_most_k_rows() -> None:
    assert len(_index(["c1", "c2"]).search("q", k=2)) == 2


def test_section_search_counts_the_tables_it_could_not_read(report: Report) -> None:
    _, index = section_search(
        "t",
        [report.document],
        cache=False,
        embedder=BagOfWordsEmbedder(),
        reranker=KeywordReranker(),
        reading=lambda path, doc_id: report.parsed,
        read=lambda path, parsed: [[]],
    )
    assert (index.skipped, index.sections) == (1, {})


def test_a_section_under_a_mid_table_header_takes_that_headers_years(report: Report) -> None:
    chunks = Inventory.build("t", [report.document], by_element())
    pairs, _ = paired(
        report.document, report.parsed, tables.read_items(report.path, report.parsed), printed={}
    )
    reading = pairs[0][1]
    reading.lines.append(
        [tables.Piece("2023", (150, 0, 170, 8)), tables.Piece("2022", (230, 0, 250, 8))]
    )
    reading.blocks = [(0, 1), (len(reading.lines) - 1, len(reading.lines))]
    reading.lines[0] = [tables.Piece("2099", (150, 0, 170, 8))]  # block 0 keeps Docling's years
    for row in reading.rows:
        row.block = 1 if row.label in ("Deposits", "Commercial paper") else 0
    years = {s.path[-1]: (s.years, s.key) for s in build_sections(report.document, chunks, pairs)}
    assert years["Unsecured:"] == (("2023", "2022"), "15. Borrowings › Unsecured: · 2023, 2022")
    assert years["Secured:"][0] == ("2025", "2024")


def test_an_empty_heading_is_a_section_with_its_blocks_years(report: Report) -> None:
    chunks = Inventory.build("t", [report.document], by_element())
    pairs, _ = paired(
        report.document, report.parsed, tables.read_items(report.path, report.parsed), printed={}
    )
    reading = pairs[0][1]
    reading.lines.append(
        [tables.Piece("2023", (150, 0, 170, 8)), tables.Piece("2022", (230, 0, 250, 8))]
    )
    reading.blocks = [(0, 1), (len(reading.lines) - 1, len(reading.lines))]
    [unsecured] = [r for r in reading.root.children if r.label == "Unsecured:"]
    unsecured.children, unsecured.block = [], 1
    found = {s.path[-1]: s for s in build_sections(report.document, chunks, pairs)}
    empty = found["Unsecured:"]
    assert (empty.index, empty.rows, empty.years) == ("2", (), ("2023", "2022"))
    assert empty.key == "15. Borrowings › Unsecured: · 2023, 2022"


@pytest.mark.parametrize(
    ("body", "order"),
    [
        pytest.param([0, 1, 2], ["On page 1", "On the twin of page 1"], id="the twin's after"),
        pytest.param(
            [2, 0, 1], ["On the twin of page 1", "On page 1"], id="the twin's placed first"
        ),
    ],
)
def test_a_twins_table_pairs_at_the_page_it_prints_on(
    report: Report, monkeypatch: pytest.MonkeyPatch, body: list[int], order: list[str]
) -> None:
    def grid(first: str) -> Grid:
        return Grid(
            rows=((first, "2025", "2024"), *_ROWS[1:]), header_rows=1, box=(50, 580, 300, 712)
        )

    parsed = docling([[grid("On page 1")], [grid("On page 2")], [grid("On the twin of page 1")]])
    parsed.body.children = [parsed.body.children[i] for i in body]
    monkeypatch.setattr(preparse, "printed_pages", lambda p: {3: 1})
    document = assembled("R-FY25", elements_of(parsed, {3: 1}), source=str(report.path))
    [first] = tables.read_tables(report.path, report.parsed)
    readings = [[replace(first, page=p)] for p in (1, 1, 2)]  # in the order they print in
    pairs, skipped = paired(document, parsed, readings, printed={3: 1})
    assert skipped == 0
    assert [table.rows[0][0] for table, _ in pairs] == [*order, "On page 2"]


def test_a_table_read_as_nothing_does_not_hold_back_the_next(report: Report) -> None:
    sales = (("Sales", "2025", "2024"), ("Revenue", "10", "9"))
    first = Grid(rows=sales, header_rows=1, box=(50, 580, 300, 712))
    second = Grid(rows=(*sales, ("Total", "10", "9")), header_rows=1, box=(50, 580, 300, 712))
    parsed = docling([[first], [second]])
    document = assembled("R-FY25", elements_of(parsed), source=str(report.path))
    [reading] = tables.read_tables(report.path, report.parsed)
    pairs, skipped = paired(document, parsed, [[], [reading]], printed={})
    assert skipped == 1, "the first, read as nothing"
    assert [table.rows[-1][0] for table, _ in pairs] == ["Total"], "the second, by its own item"
