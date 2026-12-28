# Reading as a state machine

A plan, started 2026-11-30. Not built yet: the header parse is being settled first in scratch
measurements, and lands as the machine's first part.

## The idea

A table is read top to bottom, one printed line at a time, by a machine that is always in one
state. At each gap between two lines it looks at the evidence there and either stays or changes
state. What it learns on the way (the unit, the column headings, how the header and body are
styled) is carried forward as context.

The same machine then grows outward: a page is read top to bottom as a sequence of blocks
(headings, paragraphs, tables), and a document as a sequence of pages. Context flows down the
same way, so a table inherits its scale from the line above it, the page heading or the previous
page, and a continued table inherits its column headings from the table it continues.

## Table states

| state | holds | leaves when |
|---|---|---|
| outside | text between tables (paragraphs, notes), skipped; the context carried from the table above | a title → title; a unit line → above; the next table's box → header, body under the carried header (a TableChain), or back into the body above (joined) |
| title | the table's title: up to two lines just above its box, not a unit, not prose; or a copy of its header's first line when that is one phrase in the label column. An attribute only: it never takes a line from the table | a unit line → above; the box → header |
| above | unit lines ("(₹ in crore)", "₹ in Million") | a top border → header; a column-heading line → header; a value or section row → body (headerless) |
| header | lines heading the body's columns | a header-body line → body; a section row after the column headings → body; the first value row → body |
| body | rows, section rows, totals | a mid-table header (a line naming periods) → block header; a unit line with a header below it → outside (`states.leaves`); a bottom border or footnote → below |
| block header | a header printed mid-table | as header |
| below | footnotes ("*includes …") | the table's end → outside |

A table may skip states: a headerless table goes from above straight to body.

### When the header backs up

The search takes the best exit that breaks no constraint (`states.refused`); the text rule comes
last. An exit is refused when the header does not reach the body's columns, when the body opens on a
unit line, and when it opens on column headings (Vedant, 2026-12-28): a line with nothing in the
label column, most of the figure columns that exit gives, two or more, starting with text. A phrase
across several columns counts in its first only, so a section title centred over them stays in the
body.

### What each edge passes on

A state holds its evidence (`states.Evidence`). An edge makes the next state and never edits the one
it leaves, so backing up returns to a state kept whole (Vedant, 2026-12-27).

- **Within the header** (`Header`): the evidence as it is; a search from the first line is a header
  of its own.
- **Header → body** (`into_body`): the lines, with a carried header's put on top (`Evidence.under`),
  and the columns, found on this edge. The label edge moves to the label column's; line styles and
  the body's usual style go on as they were worked out.
- **Body → outside** (`next_context`): only the `Context`.

### Out of the body, inside its box

A Docling box can hold several tables (Vedant, 2026-12-27). One edge, body → outside, and outside's
own edges read the next table's title, unit and header; new evidence joins this edge rather than
adding another, so the set stays lean.

- **Evidence so far**: a unit line below a body row, the title right above it (`_title_lines`) going
  with it. Under column headings the unit is theirs (ITC FY25 p190), so the body stays.
- **Refused** when the lines below print no header of their own.
- **Measured** over 17,817 boxes: 55 hold several tables, all verify (Bajaj, Tata, Sun Pharma, ITC,
  Reliance, HDFC). Gold with unread tables scored 0: tune 0.853 → 0.861, holdout 0.853 unchanged.
- **Known losses**: Reliance FY24 p55 and FY25 p45, split inside a tall header read too short; Bajaj
  FY24 p277, whose last row is unlabelled dashes, and FY26 p230, whose third title is too long for
  a title, not split.
- **Next evidence**: the drawn frame ending (Sun Pharma FY25 p103's titles, HDFC FY26 p378's
  signatures). Phrases of signature blocks were set aside: the frame says it without a word list.
- A box's first table keeps its key; those below take the next free indexes on the page
  (`table_eval.keyed`), so no other table's key moves.

### Out of the outside state

One test of the columns serves both (Vedant, 2026-12-24): as many of them, each holding the same kind
of data, figures or words.

| the next table | goes to |
|---|---|
| a page on, only page furniture between, the same columns or the carried header, and that header again or none | the body above: **joined** (`states.joins`) |
| no header of its own, strictly below on the page or on the next one, its values fitting the carried columns, which held something; text between is allowed | its body, under the carried header: **chained** (`states.inherits`) |
| a header of its own | its header |
| neither | its body, with no header |

Page furniture is what Docling sets aside, what the document or the facing page repeats at its
edges, and a heading only the left or only the right pages print, at the same height two pages
apart. A line under the table opening with a mark the table prints is its note (`states.unnoted`),
not text between; the notes are not kept on the table yet.

A table with no figures reads under the header above when it prints words in every column that one
does. Where labels end (`columns.label_end`) and whether the serial numbers are a column
(`Table.serials`) are settled once, with the columns.

Never joined on one page: a table broken there is broken for a reason. Values are fitted by the
column holding their right edge, with no tolerance in points, as printed or with either side of the
two boxes lined up; most lines giving a column two figures means a column more. A header is carried
from the table just above only: past a table that did not read under it, it is dropped. The carried
header moves as far as the values had to. A context flag says whether the table above has its
serial numbers in a column of their own; a table read under its header does the same, any other
decides from its own header.

## The document's shape

What the machine builds as it grows from tables to pages to documents (Vedant, 2026-11-30):

- a **Document** is a list of **Sections**;
- a Section is a list of **Subsections** (nested as deep as the filing nests them);
- a Subsection (or a Section without any) is a list of **elements** in reading order: paragraphs,
  tables, and **TableChains**;
- a **TableChain** is only tables inheriting a header: the first prints it, each next one reads
  under it (sibling notes under one header block). Any other run of tables is just elements in a
  row; a table split by a page break is one table, not a chain.

Today's `chunk.Document` is flat (the text, with tables' and headings' spans) and `read_chain` is
the TableChain's reader; the sections and subsections come with the page and document machines.

## Columns

Decided in the header state, not after it (Vedant, 2026-11-30):

1. **Layout guesses, before the machine runs**: candidate column sets from the layout alone (gutters
   the body's lines leave open, figures lining up, drawn verticals, shading bands). Guesses only:
   evidence, like shading or font.
2. **The header state decides the columns**: from its heading cells (phrases, nesting, the drawn
   lines between them) with the layout guesses as evidence; a parent heading spans its children's
   columns.
3. **The body inherits them**: rows are placed into the header's columns. In most tables the body
   creates no column the header does not see; a row that does not fit the columns is evidence
   against the path (a candidate for "does not work out").

Exceptions to "the body creates no column":

- **Headerless tables**: the header state leaves the columns undecided and the body decides them,
  from the layout guesses and its rows.
- **Previous years in brackets on the line below** (Vedant, 2026-11-30): their figures go in
  imaginary columns, each with an x of its own beside the original column it belongs to. Decisions
  made on the original carry over to it (its heading, its unit), but nothing about it changes the
  original or the coordinates the rest of the reading relies on. Rendered right beside the original.
- **Offset subtotal columns** (Vedant, 2026-11-30): under one heading, items print in an inner
  position and their subtotal offset to the right, under a short summing rule (ITC FY25 p269:
  21.87 and 60.46, then 82.33 beside the last). The offset is a second kind of imaginary axis, not
  a column: the original column keeps its whole width, and the section the items belong to records
  where its subtotal prints. Rendering prints the subtotal in the original column and adds no column
  (unlike previous years, whose imaginary columns render beside the original); the section tree
  can check the items add up to it.

Since 2026-12-25 `label_right` only finds the header and columns: a table of figures is then read
with the label column's own edge (`detect_departing`). Today's code differs: `label_right` and a median column start are guessed before the machine, and
`columns.detect` finds the columns after it, taking the header as fixed, in one pass with no way
back.

### Gutter candidates, one path (Vedant, 2026-12-01)

Drawn lines (`drawn_cuts`) are the only trusted evidence: they split the table into parts, and a
table without them is one part. Everything inferred is a candidate, judged by one set of tests.

- **Sources**: text gaps at least `TABLE_GUTTER_MIN_CHARS` (1.5) median character widths wide;
  gaps between printed figure columns (`_figure_gaps`), any width; breaks in row rules.
- **Why character widths**: x-axis spacing reads in characters, not line heights. A word space is
  about half a character, and the gutters the drawn path made in the 281 tables newly disagreeing
  with Docling piled up there (361 of 489 under one character: words, ranges, `₹`, units); gold's
  narrowest real one is 1.65 (INFY FY26 p293). 1.5 is a heuristic, lowered if gutters go missing.
- **Why figure gaps have no floor**: real figure columns print tighter than a word space (BAJAJ
  FY24 p318 at 0.02, HDFC FY25 p541 at 0.78 characters); lining up is their evidence, not width.
- **Tests**: at most `TABLE_GUTTER_SHARE` of the voting body lines print across; spans do not
  veto it; the header lets a line through it (below), or the table has no header.
- **Spans** (`phrases.spans`): figure and unit, ranges, dates, a currency sign and its figure,
  joined across a word space (a sign to the next figure at any distance, nothing between). Only
  the part's own pieces form spans, and only lines printing on both sides of the gap inside it
  vote; a veto wins at `TABLE_SPAN_VETO_SHARE` (half). A suggestion, not a rule: one row does not
  stop a gutter. Patterns grow from failures on the tune set (`U.S.$` from WIPRO FY26 p459).
- **Section headers are wormholes** (Vedant, 2026-12-02): a body line printing one phrase only
  (words within the 1.5-character floor: a section or subsection header anywhere, centred bands
  included, a lone year or "FY …", a wrapped label line) does not vote, so gutters pass through
  it; spans block, sections let through. The allowance is `TABLE_GUTTER_SHARE` of the voters only.
  A suggestion for the columns, not a section decision: which rows open sections stays with the
  body state. In the 397 verify tables losing a gutter to crossing lines, a one-phrase line was
  the crosser in most (193 gaps in small tables crossed by one alone; Bajaj FY24 p318's centred
  "Other than Permanent", "Workers"). Since 2026-12-03 the test is `header.section_row`, shared
  with the header split, and drawn lines pass section rows too (below).
- **Where the line goes: passing ranges** (Vedant, 2026-12-02): the gap is parted at header pieces'
  edges; each stretch is tested by the band climb; neighbouring passing stretches join into
  ranges; a range under `TABLE_HEADER_RANGE_MIN_CHARS` (1) wide is dropped unless it is the whole
  gap (then the body's gap, not header text, bounds it); the line goes at the middle of the widest.
  Replaced `cut_in`'s "fewest crossings, nearest the middle", which on a tie cut through a leaf
  heading rather than its parent and so refused the gap (Tata Motors FY26 p541, "Gross Block |
  Depreciation" under "CAPITAL ACCOUNTS": 75 mixed figures). The minimum sits in the valley of
  verify's range widths (a peak of cracks between words at 0.5–0.75 characters, Bajaj FY24
  p160's "For · the" at 0.54; sibling headings from 1.01, Wipro FY25 p496). Tried: the point the
  line climbs highest from (found by search, not by the evidence asked for); header words joined
  into phrases (sibling headings print as close as words: mixed words 3,077 → 3,165).
- **Labels under no heading** (Vedant, 2026-12-27, `_unheaded`): a label column often prints none,
  so the climb, asking for text on both sides, refused its gutter (Wipro FY25 p463, a gap 238 points
  wide). In the table's first part a refused gutter is cut anyway where words, not only numbering,
  print left of it with no heading over them, a heading prints over the column right of it, and none
  prints across the cut. Gold tune 0.863 → 0.872, 7 tables better and none worse; no holdout gold
  table changes. Asking for figures right of it too was tried and dropped (0.870; text tables have
  the same gutter). Known loss: Tata FY26 p367, a word of a wrapped label beside a figure.
- **Rejected**: a separate check for a drawn cell printing one figure column (`_one_column`), now
  a span; breaks as trusted lines (a rule under the figure only would split off its `₹`); other
  candidates as bounds for the vote (they may be wrong); figure gaps skipping the climb (splits
  "18 (1)" schedule marks and offset subtotals). Until `todo.md` 47, a table the page draws column
  lines in ends its labels at the first cut, one without at `_label_end`.

### Two drawn lines, one gap (Vedant, 2026-12-02)

`_one_gap` merges two drawn column lines into one cut at their middle only when they are drawn
side by side somewhere and no piece anywhere in the table, header or body, prints between them. A
piece printed across both (starting left of the left line, ending right of the right one) is over
them, not between them. Replaced "no piece between them at a height where both are drawn", which
merged ITC FY25 p156's band edge (235.7) and panel edge (264.0) into a cut through the note
numbers. Without the across-both exception, headings like "As at 31st March" over the white strip
between two shaded panels kept its edges apart as an empty sliver column (KOTAK FY26 p95, BAJAJ
FY25 p269). Measured against the old rule: verify mixed figures 2,472 → 2,376, mixed words
3,100 → 2,968, piled 265 → 198, headless 255 → 280; holdout mixed figures 331 → 295; gold tune
0.920 → 0.913 (ITC FY26 p259 #1 1.0 → 0.75: two empty columns, headings already whole; left as
is). A heading a drawn line runs through stays one cell in rendering only where the line misses
its band; the text is not a wormhole for anything else.

**The sliver** (Vedant, 2026-12-03): what prints between the two lines is judged only in the
sliver both reach (`_sliver`): each line from where it is drawn up to the first line above
printing across its x (else the table's top), and down as it is formalised (a line drawn in the
header alone carried to the body's foot). Text elsewhere does not keep them apart: a merged
heading centred over shaded sub-cells that ends a point past one edge (Wipro FY24 p304, HDFC FY25
p551, Bajaj FY24 p318's "than"), or another block's figures (Bajaj FY24 p289). Of 463 empty
columns between drawn lines in verify, 354 were these; 77 remain, with 103 lines never drawn side
by side left as they were. Measured against the commit before: verify disagree 2,674 → 2,512,
headless 281 → 277, mixed figures 2,159 → 2,152; gold tune 0.916 → 0.920. Known regressions in
`todo.md` 52: ITC FY24–26's stub in a section band now pairs with the label column's edge, and
SBIN FY26 p405/406's header lines, read as reaching the body, merge across the labels.

### One section row, two phases (Vedant, 2026-12-03)

Every reader asking whether a line is a section row calls `header.section_row`: the gutter vote and
drawn lines (`columns._voters`), a block's lead (`read._lead`), the header machine's exits
(`Evidence.section`) and the text rule (`header_rows`). Its core is one phrase; the phase decides
the rest, so the readers cannot drift apart. The caller names the phase (`state`: "header" or
"body") and passes the evidence it has: `gap`, `walls`, `edge`, `set_off` (2026-12-27).

- **Finding the header** (`state="header"`): pieces within the line's `phrase_gap`, numbering
  marks printed together set aside; set in the label column, or anywhere in a band of its own (a
  drawn line or a shading change both above and below it, `Evidence.banded`); never a row of
  column numbers nor of period headings (two periods, no prose: "from … to …" is a sentence).
  The text rule never moves a line overlapping the one above it into the body.
- **Finding columns** (`state="body"`): the header is known, so one phrase within the gutter
  floor (`gutter_floor`, the narrowest gap a column line passes through), anywhere; a number
  printed apart is a column of its own, and column numbers or periods in the body are plain text.
- **Reading rows** (`state="body"`, 2026-12-27): `rows_of` asks once per line, within the line's
  `phrase_gap`, and `Row.section` keeps the answer: every line a section row, and no
  figure. Nesting and the printed grid both read it. Before, each took any row without a
  figure for a title, so a row of dates or words ("Reporting currency | IDR | Euro") printed whole
  in its label's cell and opened a section. Gold tune 0.868 → 0.871, holdout 0.858 → 0.867.
  Known loss: a heading partway down a table with years beside it ("3. Other Information | 2026 |
  2025", ITC FY26 p219) opens no section; it is a header inside the body, an edge still to add.
- **Drawn lines pass section rows**: a column line, drawn through the body or in the header alone
  and carried to the body's foot, is judged only against the lines that vote (`_voters`).
- **Why**: BRSR tables centre their section bands ("Employees", "Permanent", "Other than
  Permanent"). The label-column test kept them in the header, where the band climb stopped on them
  (21 verify tables, 100 mixed figures); a header-only drawn line carried down was dropped where
  they crossed it (21 tables, 122). Of 1,351 one-phrase lines ending a header right of the label
  column, about 140 are such bands and most a wrapped heading's tail ("years", "(in ₹)"): a band
  of its own is what tells them apart, not position.
- **Found while measuring**: set off above only took a shaded header's top edge for a section
  (Sun Pharma FY25 p192); one join for both phases split justified labels ("Sales tax deferral…",
  Bajaj FY24 p194) or, looser, swept close value pairs into sections; two periods alone refused
  "granted from 1st April, 2021 to 31st March, 2026" (Reliance FY26 p116); numbering set aside
  while finding columns hid serial-number columns (Bajaj FY25 p348).
- **Measured** (verify, against 2026-12-02): mixed figures 2,376 → 2,159, mixed words 2,968 →
  2,969, disagree 2,697 → 2,674, piled 198 → 196, headless 280 → 281; gold tune 0.913 → 0.916;
  holdout mixed figures 295 → 293, disagree 423 → 415, no table worse. Nesting gold for Sun Pharma
  FY26 p123 now opens on its section row "Permanent employees"; the reader nests only the first
  row under it (holdout nesting 110/122 → 109/123). Of the 42 tables these two causes merged, 38
  now clean. The worse tables are right cuts exposing `todo.md` 47 (a serial or share-count column
  first, Reliance FY24 p80, HDFC FY24 p366) and one-column Docling disagreements.

### A phrase never crosses a drawn line (Vedant, 2026-12-03)

Two pieces with a vertical line drawn through their line's height between them are in different
cells, so never in one phrase (`header.apart`, the lines from `header.walls`). It holds wherever
the reader groups pieces into phrases: section rows in both phases (header exits, the text rule,
gutter voters, block leads), `phrases` where the body's columns start and in the title, and bound
phrases (`spans`). SBIN FY26 p405/406's "As on reporting date | As on reporting date", 9 points
apart across the line at 406.8, read as one phrase in the label column, so a section row; the
header ended above it and its column lines, no longer header-only, merged across the labels.
Measured against the commit before: holdout mixed words 624 → 607 (SBIN), verify headless 277 →
275, disagree 2,512 → 2,507; gold unchanged.

- **Not in value detection** (`value_row`, `label_right`): there a phrase tells a figure inside
  words from a value, and a line between them makes the figure stand alone. Right for Tata FY24
  p323's "233.43 | The loan is secured…", wrong for a heading split across cells (Sun Pharma FY26
  p301's "01, 2025 | during the year*"), a footnote mark ("(3)", Infosys FY26 p290) and garbled
  pages (Power Grid FY25 p300, FY26 p204): verify mixed figures +14, headless +7. `todo.md` 53.
- **Not in render**: by then the columns and header are decided.
- **Exit ranking left alone**: ranking a shading change above a font change would also have fixed
  SBIN, but moves 206 verify tables, most of them ITC section bands shaded like the header, where
  the font exit is right.

### Section index (Vedant, 2026-12-02)

Each section of a read table carries a dotted index from its place in the row tree (1, 1.1, 2),
separate from printed marks, which stay text, and kept out of the reranker key: the embedder gains
no meaning from the numbers. In a table of figures every heading is numbered, even one with
nothing under it ("Unsecured borrowings" with no rows is still part of the list); "Notes" and
other text-table rows take none.

### The unit is the table's (Vedant, 2026-12-20)

The header's one line stating a unit, when it reads exactly as the unit read (`Table.unit`), is no
header row, on the plain and the drawn header alike; the retrieval document's `chunk.Table`
carries the unit, and a table chunk's label states it before any scale found in the text. Its line
stays in the document's text. A unit on several lines, repeated over each column, or printed with
more ("(₹ million)*", "(₹ in Crores) %") is the columns' and stays: Tata Motors FY25 p288 prints
"(₹ in crore)" over one column and "(₹ in lakh)" over another. Found against gold: of 19 tables
whose header rows differed, 12 had the unit as an extra row. Gold header rows right 34 → 45 of
53; adjusted GriTS tune 0.920 → 0.930, holdout 0.921 → 0.933; verify headless 206 → 222 (columns
the unit alone headed), holdout 38 → 27; nothing lost (`grid_lost` counts the unit's words).

## Rows

A row holds one entry per column, so a new one starts where some column starts a new entry
(Vedant, 2026-12-26). The shape is the columns' own: drawn lines cut first, every space between two
printed lines, or in one column of them, is a candidate, a signal confirms it. `rows.row_starts`
asks it once for every kind of table; the first that answers decides. Counts are the 2,898 gold line
pairs, scored before scale words and nil counted as figures.

| step | signal | row | right on gold |
|---|---|---|---|
| lines | a line drawn between, full or broken | new | 1,793 of 1,817 |
| candidates | no gutter between the two lines | same | 114 of 118 |
| confirm | a second figure in a column of the row | new | 87 of 102 |
| default | the table draws a line under each row, none here | same | 714 of 729 |
| default | Docling's row of each line | either | 115 of 132 |

- **A gutter** is space between the two lines, or in any one column between the row so far and the
  line (Vedant, 2026-12-27): as with columns, text printing across it does not close it. A label
  centred between two rows of figures did, joining them: Wipro FY24 p434, Reliance FY25 p133. Of the
  567 tables whose mixed figures had risen, cells of several figures 589 → 148; gold unchanged (its
  counts above are from before). Known loss: ITC March 2024 p12, a wrapped label beside its centred
  figures, split by Docling's rows. Tried: the second figure asked before the gutter (151), and a
  gutter only in the second figure's own column (153); both join list rows this parts.
- **A line under each row**: no column prints two figures in `TABLE_ROW_RULE_SHARE` of the parts the
  drawn lines cut. Lines around sections only say nothing about the rows between them.
- **A figure** stands in a phrase of values alone, its scale ("₹ 52,413 crore") and nil in any case
  included, so words holding a number start nothing.
- **Docling is a stopgap**: improve the signals until its rows no longer matter; report its share.
- **Tried and left out**: bold starting or stopping (4 of 10 right), an item number (net 1 pair), a
  wide gap between lines, a label ending unfinished ("of", a comma, an open bracket: 4 pairs of 116,
  all from its word list), the default decided per part instead of per table (no difference).
  Not measured: whether the next word would have fitted (`todo.md` 70).
- **Without the "line under each row" default**: gold tune 0.843 → 0.848, holdout 0.874 → 0.860, and
  Docling decides 861 pairs instead of 132.
- **Replaced**: `wrap` and its word list, the row-ruled groups, and text tables' own path, which
  shared nothing (many tables split once the label column narrowed: TCS FY26 p318, 15 rows to 30).

## Search: scored edges, best first, backtracking

The invariant (Vedant, 2026-11-30): the machine can read every table correctly, however long the
search takes. Its edges cover every reasonable reading (each new edge agreed with Vedant first);
the weights and a clean initial read then make it fast. A table read wrongly is unreachable for one
of four causes: a bad read (the lines themselves wrong), wrong evidence (a judgement about a line
wrong), a missing edge, or a wrong column guess going in. Reachability (is the right reading among
the paths?) and ranking (is it found first?) are measured apart.

At each gap the current state has a few edges: stay, or move to one of its next states (from the
header: stay, header to body, header to body through a section row). Each edge gets a confidence
from the evidence at that gap. The search is depth-first: it takes the edge of highest confidence
and, when the path later breaks a constraint, backs up to the next edge (Vedant, 2026-11-30). The
first complete path that keeps every constraint is the reading.

- **Confidence**: hand-set points in `config.py`, one per signal, added up (Vedant, 2026-12-27; see
  "Header to body: the points"). Fitted to the labels only if hand weights plateau: 167 labelled
  tables are too few to fit freely.
- **Constraints** (what makes a path fail): a state changing inside overlapping text; a header
  that does not reach the body's columns; reaching the table's end without a body holding a value
  row; anything but titles and unit lines above the top border.
- **Bounds**: a cap on steps per table; ties go to the higher line.
- **Trace**: each table keeps its path, every edge's score, and every backtrack with its reason,
  so a wrong reading says which edge won and why.

**Built for the header split (Vedant, 2026-12-03).** `states.splits` lists every split the search
may take, in order: the exits inside the top border, then those from the first line, best first,
at most `TABLE_STATE_STEPS`; the text rule last, always. `header_extent` walks the list and takes
the first split `refused` lets through; every try lands in the trace with its reason, and only
when all are refused is the table headerless.

- **What fails a path** (`refused`): a header not reaching the body's columns, the text rule
  included; and for an exit, a body opening on a unit line (Wipro FY24 p59/61/63/64, "(₹ in
  million)" under the years). A split between overlapping lines (Kotak FY26 p72's "Name of the
  Subsidiary", centred in a tall cell) or one leaving a row that can open the body in the header
  is never offered, so it needs no check: `exits` skips the first, the bound below the second.
- **The bound**: candidates reach down to the first value row that can open the body
  (`first_value`), passing over value rows printed as headings (`heading_value`: no row label, a
  style other than the body's: Kotak FY26 p72's "2026) | 2025)", Bajaj FY26 p349's "10% | 10%")
  while a later value row can open it. Each split pays `TABLE_SPLIT_VALUE_COST` for every such row
  it keeps in the header, so lines and shading outrank figures without letting them swallow data.
- **Considered and left out**: column numbers or period headings opening the body (no case in
  verify: the one hit was a page laid sideways, `todo.md` 54); ranking shading above font (moves
  206 ITC section bands the font exit reads right).
- **Measured** against the commit before: verify mixed figures 2,152 → 2,090, mixed words 2,969 →
  2,943, headless 275 → 206; holdout mixed figures 293 → 289, headless 40 → 38, no table worse;
  gold unchanged. Of the 52 gold tables with a header to find, the right split is first for 50,
  second for 1 and the headerless fallback for 1; none is out of reach.

**Header to body: the points (Vedant, 2026-12-27).** Each exit used to score by a fixed combination
of clues, and none was offered above the first value row unless only section rows lay between, so a
header swallowed first rows printing words, dates or codes (Kotak FY26 p242, Reliance FY26 p70, SBI
FY26 p125). Now every signal at a line adds its own points (`states.signals`, `TABLE_EXIT_POINTS`),
an exit needs `TABLE_EXIT_LEAST`, and a table printing no value row is walked too.

- **For**: a line drawn above 2, the shading stops 2, the header's style stops 2, a section row 2,
  leads to the values 1, words from the label column 0.5 (at 2, a line over all-bold headings was
  enough).
- **Against**: the line still in the header's style 3; headings carrying on (dates, column numbers,
  "(Unaudited)", a unit, "Particulars") 4; each earlier line under a drawn line that had the points
  itself 5, so "Employees" beats "Male 3,661" below it; each heading value kept 0.5, as before.
- **A section row** counts when it leads to the values, or in a table printing none; with no line
  above it, only right under the headings. Without that, "To be completed" over its columns counted.
- **Measured** against the commit before: the header's end right on 104 of 116 gold tune tables (95)
  and 46 of 51 holdout (41); gold tune 0.861 → 0.868, holdout 0.853 → 0.858, holdout seen while the
  weights were set. 1,054 of 17,756 headers move. Three filings read whole: nothing lost, mixed
  figures 178 → 189.
- **Known losses**: a body row of dates alone runs into the label column once it is a body row
  (Bajaj FY26 p251, p378; Axis FY26 p587), the next fault to fix; Bajaj FY25 p343.

## Evidence

Worked out once per line or per gap, before the machine runs, so each transition reads data and
the evidence can be tested on its own. Evidence only reads the lines: judging a line may look past
its numbering marks ("A. I. Demand deposits" is one phrase), but the text that lands in the header
and rows is always exactly what was printed, numbering included.

Per line:
- **style**: font (weight, colour, size) and whether it sits on shading; the body's style is the
  commonest on its value rows
- **value row**: prints a value standing in a phrase of values (a figure inside a phrase of words,
  "Of 6, number of complaints", is not one)
- **section row**: a single phrase set in the label column, or anywhere in a band of its own
  (`header.section_row`)
- **unit line**: states only the figures' unit
- **column-number row**: only column numbers ("1 2 3 4", "234567")
- **reaches the columns**: some text ends right of where the body's non-label columns begin

Per gap:
- **drawn line**: a rule or a shading edge lies in it
- **shading change**: the text above sits on a fill and the text below does not, or the reverse
- **font change**: header-styled above, body-styled below
- **overlap**: the lines on its two sides overlap; no state change may happen there (the machine
  never cuts through printed text)

## Header to body: the order of evidence

The convention (Vedant, 2026-11-30): headers are separated from each other by vertical lines and
from the body by horizontal lines; if there are no lines, there is shading; if no shading, at
least a font difference.

1. Find the top border: a drawn line with only unit lines above it. The header opens below it.
2. Every gap from the top border to the first value row (to the table's end when it prints none) is
   a candidate, scored by the points above.
3. Take the candidate with the most points, the higher on a tie; a drawn line confirmed by shading
   or font outranks one that is not.
4. With none reaching the least points, the text rule decides.
5. The header is kept only when it reaches the body's columns (whatever those print: figures,
   dashes, dates, text); else the table is headerless, its header only the unit lines above.

## Context

| context | from | used by |
|---|---|---|
| unit / scale | unit lines above the table, the page heading, the previous page | figures' scale |
| column headings | the table above, when this one continues it with empty heading cells | header cells |
| header style, body style | the table's first header and body | recognising block headers mid-table |
| top border, header-body line | drawn lines found | footnotes below the bottom border |

## Measured so far (scratch, 2026-11-30)

Header line counts on the labelled headers (80 tune tables including 31 headerless, 33 holdout;
the labels were deleted on 2026-11-30, the gold grids and their chains taking their place):

| version | tune | holdout |
|---|---|---|
| text rule (the reader now) | 56/80 | 30/33 |
| any drawn line in the gap | 66/80 | 30/33 |
| + top border, shading, font, reaches the columns | 77/80 | 30/33 |
| + values in phrases of values, no cut through text | 79/80 | 30/33 |

Gold grids, GriTS adjusted: 0.879 → 0.888 tune, 0.877 → 0.878 holdout.

Tried and dropped: a drawn line spanning half the table's width (header rules often run only under
the figure columns); a line whose ends, or any point, meet a vertical (verticals are usually column
shading or broken at the header); font alone (section labels print in the header's style); shading
in one direction only (some filings shade the section rows, not the header).

## Steps

Each step is measured against the numbers above before the next starts.

1. **Inputs**: add fills (shaded areas), character colour and stroke-drawn bold to the kept inputs
   (`tables/rules.py`, `tables/lines.py`); one cold rebuild of the kept inputs.
2. **`tables/states.py`**: the evidence, the scored edges, the constraints and the search, header
   part first, replacing `header.header_rows` in `read.py`; it must score at least as well as the
   scratch result (`heads_f`: 79/80 tune, 30/33 holdout, gold 0.888 / 0.878), with every table
   where the two disagree sampled and judged.
3. **Block headers and footnotes**: `block_heads` and the bottom of the table move into the machine.
4. **Tests**: one parametrized table of transitions; the problem cases as samples
   (`evals/reference/tables/samples/`).
5. **Page machine**: Docling's blocks in reading order, tables inside as table machines; unit and
   headings inherited from the page and the previous table.
6. **Document machine**: pages in order; context carried across page breaks (a table continued on
   the next page, a scale stated once per section).

## Open questions

- How to recognise a table continued from the previous one (ITC FY24 p237: empty heading cells).
- Wipro FY26 p253: a period caption printed in the label cell of a shaded header band.
- Units beyond money scales ("(GJ)", "(tCO2e)", "(in kilolitres)") as unit lines.
- Dense rows where a figure sits close to words (Bajaj Auto FY26 p319): a figure lining up with
  figures on other lines may be a better test of a value than its phrase.
