# To do

cltrplusf's open work on turning a PDF into structured elements, **ranked by expected impact on
reading future filings, highest first: the order is the data, so do not sort it.** A new item goes
where its impact puts it, under the next free number. Numbers are ids, cited from code, tests and
`docs/state-machine.md`: never renumber; an item merged into another keeps its number in the
heading so a search still finds it. Score each item on the held-out set as well as the tuned one.

Ranked 2026-12-20 on the verify run tables-verify-20261220-110153 (12,626 tables: 9,960 of figures,
2,666 of text): nothing lost (0 of 599,064 printed figures, 1,611,000 words, 357,493 signs);
**2,668 of 7,118 tested totals fail**, and 6,101 of the tables of figures test none; mixed words 2,928
cells in 722 tables, mixed figures 2,090 in 559; headless 206, piled 196. Research sources:
`/Users/vedant/workspace/MLAI/projects/Entropic/reports/PDF table reading patterns.md` ("report #n"
is its ranked list). Work on the cross-check and retrieval (aigent's side) is listed after the
ranking; finished items at the end.

## Ranked

### 51 · 8 · 9 · 12 · 23 · 26 — Totals that fail, and the nesting they test

The largest measured gap: 2,668 of 7,118 tested totals fail (37%) on verify, 430 of 1,181 on
holdout. First tally the failures by cause on a sample, then fix the largest cause; the known ones:

- **Nesting chains and empty headings** (51, found with 50): prose read as a table of figures makes
  `nest` put each wrapped line one level under the last (477 verify tables 5+ deep, up to 43);
  most empty headings (739 verify, 165 holdout) are misreads, 756 of them the table's last row.
- **Ratio, average, per-share and formula rows** (26, 12): "(%)", "CRAR", per-share rows summed with
  amounts; exempt them, or test as a mean or difference (nothing published does).
- **Weights from the printed sign** (9): infer each row's ±1 from its brackets or sign; flag a miss
  of exactly twice one row (report #5).
- **Totals across a row** (23): a "Total" column summing the columns before it; nothing checks it.
- **Rounding against the unit's scale** (8): `nest.adds_up` already allows half the last printed
  digit per part plus one (the Calculations 1.1 interval, report #3); left: check that against the
  unit line's scale.

### 3 · 13 · 20 — Fused figures: two figures in one cell

Mixed figures, 2,090 cells in 559 verify tables; of the 768 XBRL facts `tables` lost to `line_rows`
on 2026-11-28, 102 were figures fused in one cell (66 with another figure, 36 with label words).
Before scoring column work on the mixed metrics, split their noise out (51: prose, ranges, IDs,
units, lists and dates are about 60% of mixed cells).

- **The digit guard** (3): only two figures stay apart; a validating number lexer (13) reads Western
  and Indian (1,23,456) grouping by pattern and flags anything else, dash as nil, the sign's source
  recorded, the unit line kept as scale metadata with its "except" clauses (report #6).
- **Fused columns split** (3, 20): per-column alignment (left, centre, right by least spread),
  median snap, and merging columns that share most of their words (TableFormer post-processing,
  report #12).

### 3 · 18 · 48 — Header phrases placed over their columns

530 of those 768 lost facts were header words over the wrong column or none; headless 206, piled
196 on verify. `table_eval` cannot see it: its header measure counts lines, not columns.

- **A header tree** (18): a header phrase spans the body columns it overlaps; one parent per header
  row; PubTables' "every column has its own cell" stop rule (report #9). Header phrases placed by
  the body's columns (3).
- **Value columns with no heading of their own** (48): under a parent ("Quarter ended" over three
  figure columns, a date under the first only) the climb refuses both gaps and the columns merge
  (`test_nest_read`'s two strict xfails). The plan's "the body creates no column the header does
  not see" needs an exception, or the state machine weighs it.

### 46 · 53 — Where the body begins

- **Tune the header/body split** (46, `states.header_extent`): the exit scores (`TABLE_EXIT_*`)
  are untuned. Against gold header rows (unit rows aside) it is right on 45 of 53 tables: shading
  change 19/19, header-styled text above 22/26, the text-rule fallback 2/4, headerless 2/4. Worst:
  TATAMOTORS FY26 p412 (11 rows for 1), BAJAJ-AUTO FY24 p299 (5 for 1), INFY FY26 p293 (9 for 3),
  ITC 2024-12-31 p5 (5 for 2). First tally which exit decides each verify table, then score each
  exit kind. Separately, the drawn header renders the unit line as a header row (gold unit read
  11/23).
- **The first value row** (53): what opens the body when the split has no clean exit.
  - Value detection with drawn lines: a figure in its own drawn cell is a value (Tata FY24 p323),
    but a heading split across cells (Sun Pharma FY26 p301) or a footnote mark ("(3)", Infosys
    FY26 p290, Wipro FY24 p271) is not. Needs a guard before `value_row` takes walls.
  - Staggered heading lines that each overlap the next (Wipro FY24 p271) pull the first value row
    up through the whole header (`first_value`'s overlap walk).
  - Done 2026-12-03: a value row in the header's style above more header lines (Bajaj FY26 p349's
    "10% | 10%", `states.heading_value`). Of the 720 verify tables printing their first value row
    in another style, 646 are labelled bold body rows.

### 67 — Headings at the wrong level, and columns that change partway down

Seen 2026-12-26 on ITC's employee benefits table (FY25 p202–203, FY24 p244–245); not yet counted.

- **A group printed under its members**: "Funded" is printed below Pension and Gratuity but spans
  both. The span is read right, the level is not: 2025 › Pension › Funded, not 2025 › Funded ›
  Pension. Idea: a heading over several columns goes above their own headings, unit lines aside.
  Count first; results print "(Unaudited)" once under several dates.
- **Section titles read as header**: "I Components of Employer Expense" and "– Recognised in the
  Statement of Profit and Loss" become header rows, and the rows under them lose their section.
- **New headings mid-table with other columns**: item 5 of section III (Current, Non-current) has
  four columns, section IV six; both are read on one set, whose extra lines (x 354 and 493 on FY25
  p203) cut through IV's figures. Idea: a block with its own columns at each new header.

### 68 — What a continued table carries from the one above

Today a table takes the whole header above or, printing one of its own, nothing. Agreed 2026-12-26
(Vedant): three ways, by which levels of that header it prints again.

- **None**: the whole header is carried, as today.
- **Some**: its own kept, the missing levels filled in from above. ITC FY25 p202: the second table
  prints Pension, Gratuity and Leave Encashment again but not the year, so its two Pension columns
  cannot be told apart. A level matches as whole headings over the same columns.
- **Its own, matching none**: no header carried, only the unit and title ("context only"), the
  tables kept apart. ITC FY25 p203 and FY24 p245, which open at item 5 of a section: they print
  headings of their own beside the first label, which the reader misses, so today they wrongly take
  the header above (as HDFC Bank FY25 p579 and ITC's exports tables do).
- **Risk**: the same table printed for the year before, its year only in the title. No year is
  filled in when a title or text between states a period.
- Count first how often some levels repeat, how often the year is the missing one, and how often a
  title between states another period.

### 47 · 25 — Where the label column ends

`columns._label_end`; the drawn path took the first part. Mixed words, 2,928 cells in 722 verify
tables, are mostly labels run into value cells.

- Decided (Vedant, 2026-12-22, replacing 2026-12-02's "numbering always joins the labels"): a
  serial-number column under a heading of its own (Sr. No.) is its own column; one with none, or
  under a heading shared with the labels, joins them, whatever the page draws. Done in
  `columns.detect` (`_serial_gap`, `_headed`) and the gold (16 tables merged). Gold adjusted, new
  gold: tune 0.794 → 0.814, holdout 0.809 → 0.807 (SBIN FY26 p387, p235 and Axis FY26 p453 down,
  not traced: holdout).
- Proposed and parked: the last boundary left of the first figure column, cuts left of it kept.
  Open: a first value column of words ("Country of incorporation"), and `read._read_table` taking
  column 0 as the labels. Meanwhile (2026-12-02) a table with drawn column lines ends its labels at
  the first cut, one without at `_label_end`.
- Found since: the climb refuses the label/value gutter when the label column has no heading, so
  the edge falls back to `label_right` (Tata Motors FY26 p412 cuts through "Gross amount", 0.91 →
  0.897 gold); `_label_end` swallows made cuts when `label_right` runs long (Bajaj FY24 p299,
  labels end at 232, estimate 358: 0.69 → 0.518; its serials now split, 0.845, the column at 251
  still swallowed).
- **Figures stuck in a label** (25): a number inside the label column's words, lost to the values.

### 27 — Scans: OCR routing per page

10 of 12 held-out results are scans. Route a page to OCR on few native characters and a large
bitmap, or `FPDFText_HasUnicodeMapError`; OCR'd words lower-trust; their sum failures to review
(report #16). Most of the 768 facts `tables` lost (3) were in OCR'd and dense quarterly results.

### 17 · 33 — Tables continued across pages

A table split by a page break is one table, stored as one (one grid over several boxes), split only
at render; read by the state machine leaving the table open in the neutral out-of-table state at
the page's foot (Vedant, 2026-11-30). Gate on page furniture only between, column x-overlap (not
count), the repeated header matched and not dropped (33), carried forward = brought forward; the
joined table sums better (report #8). `crosscheck.sheets` already carries columns across a break.
The gold holds such a table as one, its later boxes in `continued` (Vedant, 2026-12-21: Sun Pharma
FY24 p25-26, HCLTECH FY26 p197-198, HDFC Bank FY24 p257-258), scored on its first box's reading
until the reader joins them. Other cases: HCLTECH results Sep-2026
p12-p18 (entity list, holdout), Wipro FY24 p327-328, FY25 p246-247 and p463-464, FY26 p252-253.

### 58 — Table title fine tuning, and notes

The gold has titles, notes and raised marks; the reader barely reads them. With the title read from
just above a lone table (`read._over`, reach in config), and a title read on a table printing none
scored 0 (2026-12-21): title 0.447 tune, 0.506 holdout, or 0.735, 0.743 with the titles and units
the gold marks `outside` the box handed to the reader (`states.Given`); notes 0.082, 0.221. The live
reader is handed none yet. Done: raised marks are 1-2 digits, bracketed or not, or footnote symbols, never letters or
ordinals. Agreed, one measured run each (Vedant, 2026-12-20):

- **Running page headings** never a title. Docling's page header label is not enough: 17 tune and 2
  holdout tables have one labelled a section heading.
- **A continuation** takes the title of the table it continues (carried in `Context`).
- **Notes**: a line below the box opening with a mark the table uses, on a later page too: 13 gold
  tables print theirs one to six pages on (Vedant, 2026-12-21).
- **A note's mark in brackets** is the mark the cell prints: Kotak FY26 marks "Retail Banking*" on
  p104 and opens its note "(*)" on p106; the gold keeps `*` for both, and so should the reader
  (Vedant, 2026-12-22).

Which lines above are the title, not decided. Measured on 195 gold tables (2026-12-21): Docling's
nearest section heading, caption or title above the box scores 0.558 tune, 0.694 holdout; its
captions linked to the table almost never hold the title (1 of 148). Other misses: 15 titles Docling
labels a list item (numbered questions), 7 plain text, and 12 tables printing no title given a
heading further up. In-box captions (3 gold tables) are left alone.
A title printed only in the table, as a section heading row, is the title and stays a row; it is
never a header row (Vedant, 2026-12-21).

The gold labels an unlabelled row adding up the rows above it "Total" (70 rows in 22 tables;
Vedant, 2026-12-21), a word the page does not print: the reader does not write it yet.

### 59 — Tables nested in a cell

Axis FY26 p57 prints two tables inside one cell; the reader runs their words into the cell's text.
The gold holds each as a table of its own, naming the cell it prints in (`Gold.inside`). The ideal
(Vedant, 2026-12-21) is a nested grid kept in the cell itself, which neither `Grid` nor GriTS can
hold today.

### 60 — A structure free of pages

The direction (Vedant, 2026-12-21): a filing becomes a list of sections, nested as printed, holding
its text and tables whole; page numbers are metadata only. The gold checks that structure is made
properly, and the agent workflow queries it for RAG. So whatever belongs to a table (header, unit,
title, notes) is attached to it, whichever page prints it.

### 61 — "000s omitted" as a unit

SBI prints its accounts "(000s omitted)" (SBIN FY26 p210): figures in thousands. `states.scale_of`
reads no unit from it, nor `chunk`'s scale words, so its figures go unscaled (Vedant, 2026-12-21).

### 62 — OCR misspellings on scanned pages

ITC's quarterly results are scanned: one image covers the page and its text is an OCR layer, which
misreads brackets ("(₹" as "(f", "(Unaudited)" as "/Unaudited"), letters ("Ooerations", "SI."),
spaces ("ResortsLimited") and now and then a figure ("1248.47" as "1248047"). The gold is
the page as printed, so the reader is scored against true spelling it cannot read. Its 8 gold tables
are on hold (`Gold.hold`): the checks reading text as spelt skip them (Vedant, 2026-12-22). A fix
would correct the OCR text (a figure by its column's totals, a word by the filing's own vocabulary)
or OCR the page again. **Once fixed, take the 8 tables off hold** (drop `hold` in the gold file) so
every check runs on them again (Vedant, 2026-12-22).

### 63 — A PDF text layer that drops letters

Wipro FY24 p271 prints "Remeasurements", but its text layer gives "Remeaure-" + "ments", and words
hyphenated across lines inside narrow header cells come back run into the next column ("Non-con-Total
trolling"). The reader reads that text, so it cannot spell these words as printed. The table is on hold
(`Gold.hold`); take it off once the reader repairs such words (Vedant, 2026-12-22).

### 64 — Icons a legend explains

Infosys FY26 p110 marks cells with icons a legend explains; the gold keeps them as `*` and `**` and
the legend's words as notes (the gold rule), but no text on the page prints them, and the reader
reads no icons. The table is on hold (`Gold.hold`); take it off once the reader reads icons
(Vedant, 2026-12-22).

### 65 — Two periods under one heading

A heading over two figures for two periods, side by side or one over the other (a previous year in
brackets on its own line too), is a column per period under that heading, the periods a header row
(the gold rule; Vedant, 2026-12-22). Infosys FY26 p249 prints each item's 2026 figures in orange and
its 2025 figures in black on a line of their own beneath, unlabelled; the reader reads those lines
as rows.

### 44 — Figures checked across years

Each report reprints last year's figures, so the FY25 report's "FY 2023-24" column should equal the
FY24 report's own column. Match a table across two filings and compare: a label-free check of
figures, columns, signs and units, and so a measure for every item above; a difference that is no
reading error is a restatement (AlphaSense's Table Explorer flags these line by line). Belongs with
the document machine (`docs/state-machine.md`, step 6).

### 49 · 52 — Table and column edges from drawn lines

- **A table box running into what follows it** (49): HDFC FY26 p378's box takes in the signature
  block below the balance sheet, whose lines then cross the 2026 | 2025 gutter. Also 46's exposure:
  HDFC FY25 p320 keeps "Schedule" in the body, which then no longer blocks "18 | (1)".
- **Known regressions of the sliver** (52, 2026-12-03, Vedant): two drawn lines are judged one gap
  by what prints in the sliver both reach (`columns._sliver`). ITC FY24 p226, FY25 p269, FY26 p273:
  short marks inside the shaded band "4. Non-current investments" (157.0, 197.0) are wrong cuts
  already; the one at 197.0 now pairs with the label column's edge (268.7) and the cut moves to
  232.9, through the labels. A drawn line should reach the body's foot and be refused when it cuts
  what it reaches, but refusing on any crossing (verify mixed figures +188) drops inner sub-column
  lines that stop above a total ("Carried over" 4887.19) or a lower block (Power Grid FY24 p79,
  Tata tables). The refusal needs refining first.

### 45 — Every figure keeps its source

Page, box and printed line kept on each grid cell and chunk, so an answer cites the figure where it
printed (AlphaSense cites `page` plus text ranges).

### 55 — Sideways headings read as running heads

On a turned page Docling labels the sideways note heading `page_header`, so it is furniture and
never a heading, and the table under it takes the heading before it: Reliance FY25 p106, Power Grid
FY24 p181/262, FY25 p214/301 ("Note 4: ... (Contd.)"). The text says heading plainly: a note
number opening it, the heading colour and weight, and it prints once, not on every page. Look at
what Docling's furniture labelling sees first; any rule here goes on held-out pages too.

### 69 — Bullet dashes read as nil figures

A dash right of the label edge with words after it ("– Pension", "Assets – Non-Current") counts as
a nil figure. Small: in the tables of 37 filings some 875 dashes open a line of words, most of them
in the label column, where no dash is a value. Tried 2026-12-26 as "words follow it in its phrase":
no gold table better, two worse (Reliance FY24 p121 1.000 to 0.905), so left out. A bullet and a
nil dash are one character, so no character mapping can part them.

### 14 · 15 — Cells that are not figures

- **FinTabNet.c conventions** (14): glue a lone `₹`/`$` to its number, strip dot leaders; spacer
  rows are not structure, a top or bottom one-cell row is caption or footer, a note column is never
  summed (report #14).
- **Footnote markers by geometry** (15): small, raised glyphs go to a footnote field (report #10).

### 70 — Would the next word have fitted: a possible row signal

An idea to try, not measured; Vedant judged it weak on its own (2026-12-26). Text wraps only when
its line is full, so if the upper line's width, a space and the lower line's first word come to no
more than the widest line in that column, the break was meant and a new entry starts.

- **Case for it:** Bajaj FY25 p269, "Authorised" and "300,000,000 equity shares…" between the same
  two drawn lines, read as one row. Needs no capitals, bold or word lists.
- **Known weak spots:** a column of short lines hides its real room; indents; cells broken early on
  purpose (addresses, lists), which it would split.
- **First step:** its accuracy on the gold line pairs, label column only, before it joins any rule.

### 19 · 21 — Thresholds and wraps

- **Font-relative thresholds** (19, poppler): gaps as fractions of the font size, not points
  (report #11).
- **A second signal for wrap joins** (21): row pitch, and "no token in any numeric column" as a
  continuation candidate; log where it disagrees with the word rules (report #13).

### 10 · 11 — Totals found and tied without keywords

- **Keyword-free total finding** (10, Déjean, US9965809): a stack parser tests each value against
  sums of the values above; the densest column's structure checked on the others (report #4).
- **Cross-statement identities and roll-forwards** (11): opening + movements = closing; the balance
  sheet balances; the P&L ties to the cash flow (report #15).

### 6 · 29 · 30 · 32 · 35 — Measurement

- **Time split** (6): freeze the rules, score only on quarters filed after the freeze.
- **Error injection** (29): perturb a digit or drop a row and check the sum check catches it.
- **An outside reference** (30): FinTabNet test / PubTables-v2 long tables.
- **Row hierarchy ground truth** (32): XBRL presentation order plus calculation arcs.
- **A metric for number fidelity** (35): nothing public scores it.

### 24 · 31 — Bilingual filings

Out for now (24, Vedant, 2026-11-28: English tables first): every PDF is checked for mostly-Hindi
pages before it joins the data (CANBK 484/621 and BANKINDIA 192/373 dropped; SBIN's 2/593 kept).
Long term (31): government-owned companies publish Hindi beside English and Devanagari extracts
garbled (vowel signs on lines of their own); detect the language per page, then repair or read the
English twin. Gold has no bilingual tables yet (Vedant, 2026-12-20: English first): when this
starts, add a bilingual group to gold (CANBK, BANKINDIA; re-download and parse them), scored on
its own, outside the 0.95 exit.

## aigent's side: the cross-check and retrieval

Not ranked above: these measure or use the reading rather than make it.

- **3 — The cross-check reads `tables`, not `line_rows`**: held (2026-11-28). `filed.with_tables`
  agreed on 515 fewer XBRL facts (21,434 to 20,919); its causes are ranked above (fused figures,
  header placement, scans). Switch at 21,434 or more; then **42**, remove `line_rows`' re-rowing and
  its tests.
- **5 — Three outcomes from the XBRL diff**: pass, our extraction error, the filer's own
  inconsistency (report #1, DQC 0126).
- **34 — Aligning iXBRL facts to PDF cells at scale.**
- **1 (left)** — a facts DB of the held-out set's own, for the cross-check.
- **38 — `crosscheck --recheck --write`**, once parsing is settled; Vedant runs it.
- **36 — Section search as an agent tool**: an agentic call, Vedant's to make.
- **37 — The 11-26 retrieval round** (aigent LOG 11-26): basis/framework labels on chunks, IFRS
  chunks flagged, section label on Total/Others keys, `vocab.rupee` in the chunker; a re-index.
- **40** — `aigent.facts.nse.list_filings` crashes on a legacy listing row whose `broadCastDate` is
  None (AXISBANK, HCLTECH, KOTAKBANK).
- **43** — aigent's untracked `evals/reports/retrieval.jsonl+retrieval-tables-20261127-1455.md`:
  keep or delete.

## Done

By number.

- **1 — Held-out set** (2026-11-28): FY26 annual reports and Jun/Sep-2026 results of AXISBANK,
  HCLTECH, INFY, SBIN, TCS under `aigent/corpus/holdout/`, XBRL beside them, opened only to score a
  change; wired into `table_eval.py --set holdout`. First score: 0 of 97,511 numbers lost; totals
  55.7% against 61.3% on verify. KOTAKBANK moved to training (Vedant: a company doing that badly
  means the training set is not diverse enough).
- **2 — Previous-year figures in brackets** (2026-11-28, `tables/prior.py`): folded into the row
  above where the report says so in print. Kotak 38.6% → 57.9% of totals; CANBK held out 24.4% →
  27.4%, then dropped with the bilingual filings; held-out match now BEL FY26.
- **4 — Conservation and placement** (2026-11-28/29, `tables.quality`): words, signs and figures
  conserved; `mixed` (figures, words), `piled`, `headless` per table, run against run
  (`table_eval --compare`); "dated once" retired.
- **7 — Incremental eval** (2026-11-28): per-table records, `--make-sample`, `--sample` against the
  latest full run, aigent `crosscheck --sample`; a full run before each push (`.githooks/pre-push`).
- **16 — Sideways tables** (2026-11-28, now `preparse`): a page mostly printed at 90/270 is turned
  upright before Docling reads it; 43 PDFs, 494 pages.
- **22 — Two readers agree** (2026-11-29, `tables.columns`, stage A): Docling's columns only a check
  (`disagree`). Verify headless 2,187 → 1,579, mixed words 7,800 → 3,851. Stages B (header lines by
  the two-level rule) and C (ranges and unit-only labels in the metrics) folded into 3 · 18 · 48
  and 51 above.
- **28 — GriTS** (`evals/grits.py`, `evals/gold.py`): the gold grids scored as published and
  adjusted for financial tables.
- **39 — Push and the aigent bump**: cltrplusf PR #7 merged; aigent PR #35 locks cltrplusf main.
- **41** — `table_eval.py --all` names the PDFs it could not read.
- **50 — Index sections in the table** (2026-12-02): `read.sections` numbers each heading in print
  order among its siblings (`Section.index`, kept out of `key`).
- **54 — Tables printed level on a page turned upright** (2026-12-19/20): a turned page still
  printing `UPRIGHT_TWIN_SHARE` of its characters level gets a twin; each item kept from the copy
  where it reads level, placed in the twin's reading order (366 of 368 reference items), text in a
  dropped picture kept. 16 pages in 6 PDFs. Verify: 11 tables better, none worse.
- **56 — Pairing held back by an unread table** (2026-12-20): `sections.paired` walks
  `corpus.matched`; pairing changed on 7 of 34 annual PDFs (Power Grid FY24: 691 of 692 tables had
  been skipped).
- **57 — Empty-body items take the next table's match** (2026-12-20): `matched` passes over an item
  with no rows, caption or footnote; 13 tables in 5 PDFs now re-rowed.
- **66 — Double pages cut in two before the parse** (2026-12-24, `preparse.spreads_of`): 2,560 of
  2,635 cut, in 25 PDFs. Kept whole: text or a drawing over the middle, or a table over it (every
  row line of the right half level with the left's, row labels on the left only; Vedant's rule, in
  place of a count of lines). All 117 flagged of 1,922 were viewed under the first rule: 4 wrong
  cuts, all whole now. Docling's own table boxes cross the middle on 10 pages, all kept whole.
  Splitting after the parse instead was measured on 67 pages and dropped (Vedant): gold rows with
  every figure right 275 against 278 of 456, but 35 pages have one half sideways, read wrongly
  whole, and 248 mix the halves' order. Not covered: a table over the middle with no lines drawn.
