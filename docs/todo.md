# To do

Ranked by expected impact on reading future filings, highest first: the order is the data, so do
not sort it. Work top-down once the held-out eval is ready, and score each item on the held-out set
as well as the tuned one. Sources are in
`/Users/vedant/workspace/MLAI/projects/Entropic/reports/PDF table reading patterns.md` ("report #n"
is its ranked list).

## Measurement first

1. **Held-out set** (built 2026-11-28): FY26 annual reports and Jun/Sep-2026 results of AXISBANK,
   HCLTECH, INFY, SBIN, TCS under `aigent/corpus/holdout/`, XBRL beside them. Opened only to score
   a change, never to tune one. First score: 0 of 97,511 numbers lost; totals 858/1,540 (55.7%)
   against 61.3% on the verify set. **KOTAKBANK moved to training** (Vedant, 2026-11-28: a company
   doing that badly means the training set is not diverse enough). Still to do: wire the held-out
   set into `table_eval.py` and give it a facts DB of its own for the cross-check.
2. **Previous-year figures in brackets** (found in Kotak, 2026-11-28): related-party and similar
   tables print each item's prior-year figures on the line below, in brackets, unlabelled; the
   report says so in print ("figures in brackets relate to previous year", pp. 208-209). 21
   tables, 126 of 126 tested totals fail; Kotak outside them 59.4%. None of the nine verify
   companies states the convention. Plan first. Held-out match: CANBK FY26 (states it on pp. 420,
   516, 518; its tables unopened), the only one of ten more banks' FY26 reports that does; the
   other nine (AUBANK, BANDHANBNK, BANKBARODA, FEDERALBNK, IDFCFIRSTB, INDUSINDBK, PNB, UNIONBANK,
   YESBANK) are a fresh held-out pool, unopened. Kotak FY25 would be a second training example.
   Built 2026-11-28 (`tables/prior.py`): Kotak 38.6% to 57.9% (the false tests gone; its related-
   party tables total across rows, which nothing checks yet); CANBK held out 24.4% to 27.4%.
   CANBK looked at, then **dropped with every bilingual filing** (Vedant, 2026-11-28: English
   tables first): its Hindi tables read garbled (9.4% of their totals add up, English 34.6%).
   BANKINDIA (192 of 373 pages Hindi) dropped too. Held-out match now **BEL FY26** (states the
   note, English only; outside banks and software, the only fit). HAL and SAIL state it too.
   COALINDIA, IOC, NTPC did not open as PDFs. CANBK's English failures are kept as items below.
3. **Cross-check reads `tables`, not `line_rows`**: held (2026-11-28). `filed.with_tables` is
   built and tested but agrees on 515 fewer XBRL facts (21,434 to 20,919): of 768 lost, 530
   header words placed over the wrong column or none, 102 figures fused in one cell (66 with
   another figure, 36 with label words), 48 label or rule; mostly OCR'd and dense quarterly
   results. `table_eval` sees neither: header counts lines, not columns; "numbers kept" counts
   digits in any cell. Next: eval metrics for both, the digit guard (only two figures stay apart),
   header phrases placed by the body's columns, fused columns split; switch at 21,434 or more.
4. **Conservation and placement**: built 2026-11-28 (`tables.quality`, in `table_eval --all`):
   words, signs, fused value cells, value columns dated once. Verify set: 0 of 1,556,994 words and
   0 of 345,702 signed figures lost; 5.47% of value cells fused. Left: sharpen the dated-columns
   measure (about 35% fail even on `line_rows`; columns that print no date legitimately).
   2026-11-29, Vedant: "fused" became **mixed**, value cells stricter: only cells a figures
   table's rows hold values in (no header, title or label words), figures-only cells of text
   tables, dates, currencies and scale words excused; no prose exemption (on verify it hid ~3,300
   labels run into value cells of 5,544 prose cells). Old rule 4.76%; new in the baseline below.
   Left: ~2,200 prose cells of text-like tables read as figures (directories, CSR lists).
   2026-11-29, Vedant: a metric per major problem, regressions reported run to run
   (`table_eval --compare`, after every `--all`; not a push gate). `mixed` split into figures and
   words; "dated once" retired (of its 7,330 failing verify columns, ~4,550 print words but no
   date, legitimately) for **piled** (two dates or more over one column; ~750) and **headless**
   (no header words over a value column; ~840). Each table's kind recorded, so a run shows flips.
5. **Three outcomes from the XBRL diff**: pass, our extraction error, the filer's own inconsistency
   (report #1, DQC 0126).
6. **Time split**: freeze rules, score only on quarters filed after the freeze.

7. **Incremental eval** (built 2026-11-28): `table_eval.py --all --set verify|holdout` writes
  per-table records; `--make-sample NAME --metric M` cuts the worst tables; `--sample NAME` scores
  them in seconds against the latest full run; aigent `crosscheck --sample FILE [--reader
  tables]` checks only those documents' facts. Fix several things on samples, then one full run
  before the push (`.githooks/pre-push` refuses a stale one).

## Totals and arithmetic

8. **Rounding as intervals**: already built: `nest.adds_up` allows half the last printed digit
   per part plus one, which is the Calculations 1.1 interval rule (report #3). Left: check the
   rule against the unit line's scale.
9. **Weights from the printed sign**: infer each row's ±1 from brackets/sign; flag a miss of exactly
   twice one row (report #5).
10. **Keyword-free total finding** (Déjean, US9965809): a stack parser tests each value against sums
   of the values above; the densest column's structure checked on the others (report #4).
11. **Cross-statement identities and roll-forwards**: opening + movements = closing; balance sheet
   balances; P&L ties to cash flow (report #15).
12. **Average, ratio, per-share, formula rows**: exempt or test as mean/difference; nothing published.

## Number tokens

13. **Validating number lexer**: Western and Indian (1,23,456) grouping by regex, anything else
    flagged; dash-as-nil; sign source recorded; unit line kept as scale metadata with "except"
    clauses (report #6).
14. **FinTabNet.c conventions**: glue a lone `₹`/`$` to its number, strip dot leaders, spacer rows
    are not structure, a top/bottom one-cell row is caption/footer, note column never summed
    (report #14).
15. **Footnote markers by geometry**: small, raised glyphs go to a footnote field (report #10).

## Geometry

16. **Sideways tables**: built 2026-11-28 as a pre-parse (`upright.py`): a page whose characters
    mostly sit at 90/270 (its own `/Rotate` counted) is turned upright before Docling reads it.
    43 PDFs, 494 pages; 35 of the 50 worst-fused tables were sideways. Mock on HDFC FY25: fused
    7.6% to 3.0% on its turned pages, 260/260 other pages unchanged. Re-parse: `reparse.py`.
17. **Tables continued across pages**: gate on page furniture only between, column x-overlap (not
    count), header matched not dropped, carried-forward = brought-forward, joined table sums better
    (report #8). `crosscheck.sheets` already carries columns across a page break; generalise.
    Deferred (Vedant, 2026-11-30): a table split by a page break is one table, stored as one (one
    grid over several boxes), split only at render; read by the state machine leaving the table
    open in the neutral out-of-table state at the page's foot. Until then such tables are an
    accepted regression and kept out of the gold chains. Cases: HCLTECH results Sep-2026 p12-p18
    (entity list, holdout), Wipro FY24 p327-328, FY25 p246-247 and p463-464, FY26 p252-253.
18. **Header tree**: a header phrase spans the body columns it overlaps; one parent per header row;
    PubTables' "every column has its own cell" stop rule (report #9).
19. **Font-relative thresholds** (poppler): gaps as fractions of font size, not points (report #11).
20. **Per-column alignment** (left/centre/right by least spread), median snap, merge columns sharing
    >60% of words (TableFormer post-processing; report #12).
21. **Second signal for wrap joins**: row pitch, and "no token in any numeric column" as a
    continuation candidate; log where it disagrees with the word rules (report #13).
22. **Two readers agree** (Tabula `isTabular`): flag tables where Docling's grid and ours disagree
    2026-11-29, Vedant: built as `tables.columns`; Docling's columns only a check (`disagree`).
    Stage A (columns, placement, label edge without Docling) on verify: headless 2,187 to 1,579,
    mixed words 7,800 to 3,851, mixed figures 1,727 to 1,559, piled 715 to 675; holdout all down.
    Next: B, header lines by the two-level rule and one collapsed label per column; C, ranges and
    unit-only labels in the metrics. Composite pages (ITC FY24 p349) stay Docling's to split.
    on rows or columns.

## Found in the training additions (Kotak, Canara)

23. **Totals across a row**: a "Total" column summing the columns before it; nothing checks it.
24. **Bilingual filings stay out for now**: every PDF is checked for mostly-Hindi pages before it
   joins the data (CANBK 484/621 and BANKINDIA 192/373 dropped; SBIN's 2/593 kept).
25. **Figures stuck in a label**: a number inside the label column's words, lost to the values.
26. **Ratio rows summed with amounts**: "(%)", "CRAR", per-share rows excluded from sums.

## Scans

27. **OCR routing per page**: few native chars plus a large bitmap, or `FPDFText_HasUnicodeMapError`;
    OCR words lower-trust; sum failures to review (report #16). 10 of 12 held-out results are scans.

## Evaluation tooling

28. **GriTS** for grid scoring on a labelled held-out sample, beside exact (row, column, value)
    matches; `table-transformer/src/grits.py` (path and licence unverified).
29. **Error injection**: perturb a digit or drop a row and check the sum check catches it.
30. **Cross-check on FinTabNet test / PubTables-v2** long tables as an outside reference.

## Long term

31. **Support for bilingual filings** (Vedant, 2026-11-28). Government-owned companies publish
   Hindi beside English; Devanagari extracts garbled (vowel signs on lines of their own). Detect
   the language per page, then repair or read the English twin.

## Gaps nobody has published (our designs; record each as a hypothesis)

32. Indent/bold row hierarchy: XBRL presentation order plus calculation arcs as ground truth.
33. Repeated-header detection on continuation pages.
34. Aligning iXBRL facts to PDF cells at scale.
35. A metric for number fidelity (nothing public scores it).

## Carried over from earlier sessions

36. **Section search as an agent tool** (aigent): an agentic call, Vedant's to make.
37. **The 11-26 retrieval round** (aigent LOG 11-26): basis/framework labels on chunks, IFRS chunks
    flagged, section label on Total/Others keys, `vocab.rupee` in the chunker; needs a re-index.
38. **`crosscheck --recheck --write`**, once parsing is settled; Vedant runs it.
39. **Push `vedant` and open the PR** (f05a8a6, ca1313d, 2c225a2 and what follows); then
    `uv lock --upgrade-package cltrplusf` in aigent.

## Bugs and cleanups found 2026-11-28

40. `aigent.facts.nse.list_filings` crashes on a legacy listing row whose `broadCastDate` is None
    (AXISBANK, HCLTECH, KOTAKBANK).
41. `table_eval.py --all` reports "1 PDFs unread" without naming it: now named (2026-11-28): `results/TATAMOTORS-2023-06-30.pdf` has no cached Docling reading.
42. `line_rows`' re-rowing is dead once the cross-check reads `tables`; remove it and its tests.
43. aigent's untracked `evals/reports/retrieval.jsonl+retrieval-tables-20261127-1455.md`: keep or
    delete.

## From the AlphaSense research (2026-11-30)

44. **Figures checked across years**: each report reprints last year's figures, so the FY25
    report's "FY 2023-24" column should equal the FY24 report's own column. Match a table across
    two filings and compare: a label-free check of figures, columns, signs and units; a difference
    that is no reading error is a restatement (AlphaSense's Table Explorer flags these line by
    line). Belongs with the document machine (`docs/state-machine.md`, step 6); after stage 4.
45. **Every figure keeps its source**: page, box and printed line kept on each grid cell and chunk,
    so an answer cites the figure where it printed (AlphaSense cites `page` plus text ranges).

## From the column-gutter session (2026-12-01)

46. **Tune the header/body split** (`states.header_extent`): the exit scores (`TABLE_EXIT_*`) are
    untuned. Against gold header rows (unit rows aside) it is right on 45 of 53 tables: shading
    change 19/19, header-styled text above 22/26, the text-rule fallback 2/4, headerless 2/4.
    Worst: TATAMOTORS FY26 p412 (11 rows for 1), BAJAJ-AUTO FY24 p299 (5 for 1), INFY FY26 p293
    (9 for 3), ITC 2024-12-31 p5 (5 for 2). First tally which exit decides each verify table, then
    score each exit kind. Separately, the drawn header renders the unit line as a header row
    (gold unit read 11/23).
47. **Revisit where the label column ends** (`columns._label_end`; the drawn path took the first
    part). Proposed and parked: the last boundary left of the first figure column, cuts left of it
    kept (a numbering column stays its own). Open: a first value column of words ("Country of
    incorporation"), and `read._read_table` taking column 0 as the labels (numbering plan).
    Meanwhile (2026-12-02) a table with drawn column lines ends its labels at the first cut, one
    without at `_label_end`. Found since: the climb refuses the label/value gutter when the label
    column has no heading, so the edge falls back to `label_right` (Tata Motors FY26 p412 cuts
    through "Gross amount", 0.91 → 0.897 gold); `_label_end` swallows made cuts when `label_right`
    runs long (Bajaj FY24 p299, labels end at 232, estimate 358: 0.69 → 0.518).
    Decided (Vedant, 2026-12-02): everything left of the label end is one column, numbering marks
    ("(a)", "6.", Sr. No.) included, whatever the page draws; the gold comparison to merge gold's
    columns left of its label column the same way. Next after the section index (50).
48. **Value columns with no heading of their own**: under a parent ("Quarter ended" over three
    figure columns, a date under the first only) the climb refuses both gaps and the columns merge
    (`test_nest_read`'s two strict xfails). A rule to find: the plan's "the body creates no column
    the header does not see" would need an exception, or the state machine weighs it.
49. **A table box running into what follows it**: HDFC FY26 p378's box takes in the signature
    block below the balance sheet, whose lines then cross the 2026 | 2025 gutter. Found with the
    wormholes (one-phrase signature lines left the vote, the allowance shrank). Also todo 46's
    exposure: HDFC FY25 p320 keeps "Schedule" in the body, which then no longer blocks "18 | (1)".
50. **Index sections in the table** (Vedant, 2026-12-02): each section and subsection gets an index
    from its place in the tree (1, 1.1, 1.2, 2, …), separate from printed marks, which stay text;
    each row carries its path ("2.1 Workers › Permanent › Male") for retrieval.
    Done (2026-12-02): `read.sections` numbers each heading in print order among its siblings, and
    `Section.index` carries it, kept out of `key` (the embedder gains nothing from numbers). In a
    table of figures every heading counts, even with no rows under it; "" at the top level.
51. **Nesting chains and empty headings** (found with 50): prose read as a table of figures makes
    `nest` put each wrapped line one level under the last (477 verify tables 5+ deep, up to 43);
    most empty headings (739 verify, 165 holdout) are misreads, 756 of them the table's last row.
    Separately, the mixed-cell metrics count noise (prose, ranges, IDs, units, lists, dates: about
    60% of mixed cells); split it before scoring column work on them.
52. **Known regressions of the sliver (2026-12-03), to come back to** (Vedant): two drawn lines
    are judged one gap by what prints in the sliver both reach (`columns._sliver`).
    - ITC FY24 p226, FY25 p269, FY26 p273: short marks drawn inside the shaded band "4.
      Non-current investments" (157.0, 197.0) are wrong cuts already; the one at 197.0 now pairs
      with the label column's edge (268.7) and the cut moves to 232.9, through the labels. A
      drawn line should reach the body's foot and be refused when it cuts what it reaches, but
      refusing on any crossing (measured: verify mixed figures +188) drops inner sub-column lines
      that stop above a total ("Carried over" 4887.19) or a lower block (Power Grid FY24 p79,
      Tata tables). The refusal needs refining first; a share of voting lines was not measured.
    - SBIN FY26 p405/406: fixed 2026-12-03 (a phrase never crosses a drawn line).
53. **The first value row** (found with 46, 2026-12-03): what opens the body when the header split
    has no clean exit.
    - Value detection with drawn lines: a figure in its own drawn cell is a value (Tata FY24 p323),
      but a heading split across cells (Sun Pharma FY26 p301) or a footnote mark ("(3)", Infosys
      FY26 p290, Wipro FY24 p271) is not. Needs a guard before `value_row` takes walls.
    - A value row in the header's style above more header lines (Bajaj FY26 p349's "10% | 10%"):
      done 2026-12-03 (`states.heading_value`, a signal in the header search). Of the 720 verify
      tables printing their first value row in another style, 646 are labelled bold body rows.
    - Staggered heading lines that each overlap the next (Wipro FY24 p271) pull the first value
      row up through the whole header (`first_value`'s overlap walk).
54. **Tables printed level on a page turned upright** (Vedant, 2026-12-03, next after the header
    search): `upright` turns a page by the angle most of its characters print at, so on a page
    holding a sideways table and a level one the level table is laid on its side (Power Grid FY26
    p325 #1, 1,091 level characters to 2,069 sideways). 314 pages are turned across verify and
    holdout; 26 keep at least 10% of their characters at the other orientation, 16 at least 20%
    (Power Grid FY24–26 mostly; Reliance FY25 p106, FY26 p146; Sun Pharma FY26 p7). Each table
    should be read in the turn where its own characters are level, Docling's parse included.
    Built 2026-12-19: a turned page still printing `UPRIGHT_TWIN_SHARE` (0.25) of its characters
    level gets a twin appended to the copy as printed; Docling parses both, each item is kept from
    the copy where more than half its characters print level, and the twin's items join its
    printed page. 16 pages in 6 PDFs (Power Grid FY24–26, Reliance FY25/26, Sun Pharma FY26)
    re-parsed. `twin_audit.py` over the 16: no character never read or kept twice. Verify against
    8203458: no table worse, 11 better (mixed words 2,943 → 2,928, Docling disagreements 2,506 →
    2,501, totals failing 2,669 → 2,668); holdout identical; gold unchanged. All 12 level tables
    on those pages checked by image. Left open:
    - **Order on the page**: done 2026-12-20. Each top node kept from the turned copy now goes
      just before the twin's dropped item covering most of it, as printed (the twin's Docling
      order is the spread's); one under none follows the turned item before it, the first ones
      before the first placed; a node holding another page's items stays. `elements_of` puts a
      twin's elements on the page it prints on, in the body's order. Scored on the 16 pages
      against a hand-read reference (`notes/wip/twin_order_reference.json`, 368 items, each under
      its true heading): append (before) 222, all turned items before the first anchor 349, this
      366. The two left are Docling's own order (Power Grid FY25 p192's "Annexure-VIII" line,
      Reliance FY25 p106's duplicate "(₹ in crore)"). Not shown by a test: a turned page's item
      dropped there still counting toward its group's place (a contrived layout).
    - **Text lost with its picture**: done 2026-12-19. Deleting a dropped picture deletes what it
      holds, so level text inside a picture dropped on the twin was kept in neither copy: Power
      Grid FY25 p192's signature block (57 characters, the caption of a text-less picture) and Sun
      Pharma FY26 p7's six chart titles and units (210, in charts whose figures print sideways). A
      picture, or an item printing nothing, now stays in a copy while it holds an item kept there;
      a picture's text is its children's, so nothing reads twice. `twin_audit.py` over the 16
      pages: nothing lost, never read or kept twice (its coverage no longer counts a picture's box).

55. **Sideways headings read as running heads** (Vedant, 2026-12-19, found drafting the twin
    order reference): on a turned page Docling labels the sideways note heading `page_header`,
    so it is furniture and never a heading, and the table under it takes the heading before it.
    Reliance FY25 p106 ("1. Property, Plant and Equipment, Spectrum, ..." up the left edge),
    Power Grid FY24 p181/262, FY25 p214/301 ("Note 4: ... (Contd.)"). The text says heading
    plainly: a note number opening it ("1.", "Note 4:"), the heading colour and weight, and it
    prints once, not on every page as a running head does. Look at what Docling's furniture
    labelling sees first; any rule here goes on held-out pages too.

56. **Pairing held back by an unread table** (found with the restructure, 2026-12-20): done
    2026-12-20. `sections.paired` did not advance past a rendered table it matched but could not
    read, so the next table could match the same item again. With an empty-body item (57)
    unread, every later table re-matched it and was skipped: section search dropped 691 of Power
    Grid FY24's 692 tables, and some on HDFC Bank FY24/25, Power Grid FY25/26, Reliance FY24 and
    SBI FY26. `paired` now walks `corpus.matched` like `with_line_rows` and `with_tables`, its
    own loop gone (test: "a table read as nothing does not hold back the next"). Pairing differs
    on those 7 of 34 cached annual PDFs and no other.
57. **Empty-body items take the next table's match** (found with 56, 2026-12-20): done
    2026-12-20. Docling sometimes gives a table item with no body rows (34 across the cached
    annual PDFs, none with a caption or footnote: Power Grid FY24 items 1, 199-203; Reliance FY24
    14; HDFC Bank FY24 30, 435-436; SBI FY26 544-549). It renders no table, but an empty body sits
    inside any table's rows, so the rendered table after it was matched to it and left as Docling
    read it. `corpus.matched` now passes over an item with no rows, caption or footnote. 13 tables
    in 5 PDFs are now re-rowed (SBI FY26 544-549, Power Grid FY24 202 and FY26 22-24, Reliance FY24
    14); they are non-financial (board attendance, the GRI index), so the line reader splits wrapped
    names and labels there as it does on such tables elsewhere.
