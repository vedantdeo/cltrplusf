"""Settings for parsing, chunking and search: models, budgets of characters, and ranking depths.

Values only. The corpus location is not a setting: a caller names it in `CLTRPLUSF_HOME`.
"""

from __future__ import annotations

# Its 1024 dimensions and 512-token limit are read off the model, not set here.
EMBED_MODEL = "BAAI/bge-large-en-v1.5"

EMBED_BATCH = 64

EMBED_LOG_EVERY = 1024  # texts embedded between progress lines

EMBED_SAVE_EVERY = 4096  # texts a cached build embeds between writes of its store

# Query prefixes for models that do not declare one in `prompts`, from each model card; a model
# neither declares nor lists here is refused. "" is a model that wants none.
EMBED_QUERY_PREFIXES: dict[str, str] = {
    "Alibaba-NLP/gte-modernbert-base": "",
    "BAAI/bge-large-en-v1.5": "Represent this sentence for searching relevant passages: ",
    "BAAI/bge-small-en-v1.5": "Represent this sentence for searching relevant passages: ",
}

# Local models load at this precision, whatever their files declare.
LOCAL_MODEL_DTYPE = "float32"

# In characters, not tokens: the tokenizer belongs to the embedding model. ~1200 chars is ~300
# tokens, leaving room under the model's 512 before it starts truncating.
CHUNK_CHARS = 1200

CHUNK_OVERLAP_CHARS = 200

CHUNK_OVERLAP_SENTENCES = 1

CHUNK_MAX_CHARS = 2000

CHUNK_MIN_CHARS = 80

# `by_element` budgets: a piece ends only between rows, sentences or lines; one longer stays whole.
ELEMENT_TABLE_CHARS = 1000

ELEMENT_TEXT_CHARS = 1000

# What `by_heading` accepts as a heading in PDF text, where no markup survives to say so.
HEADING_MAX_CHARS = 80

HEADING_MAX_WORDS = 12

HEADING_MIN_CAPITAL_RATIO = 0.6

# How many chunks a retriever returns, and therefore how many an answer can cite.
TOP_K = 5

# BM25's two shape parameters, at the values the literature settled on. `K1` is where term
# frequency saturates; `B` is how hard a long chunk is penalised (0 not at all, 1 fully).
BM25_K1 = 1.5

BM25_B = 0.75

# How deep each ranker's list goes into fusion. Past this the reciprocal contributions are all
# but identical, so the tail adds runtime and noise rather than signal.
FUSE_DEPTH = 100

# Reciprocal rank fusion's damping constant. At 60 the gap between rank 1 and rank 2 is small, so
# a chunk both rankers like beats one that only the loudest ranker put first. Lower it to trust
# first places more.
RRF_K = 60

# The reranker reads every candidate with the query, so this is a forward pass per row, not a
# lookup. Retrieve this many cheaply, score them all, keep the best TOP_K.
RERANK_MODEL = "BAAI/bge-reranker-v2-m3"

RERANK_CANDIDATES = 20

RERANK_BATCH = 32

# The method to rank with outside the eval: the best on questions not written from the passages.
SEARCH_METHOD = "hybrid+rerank"

# How many keys a keyed search reads from each ranker, enough to reach RERANK_CANDIDATES chunks.
KEY_DEPTH = 400

# What counts as page furniture in a PDF, where no markup survives to say what is a running header.
# Only lines this close to the top or bottom of a page are candidates; one whose digits-masked form
# reaches this fraction of the pages is furniture. Below the page floor, nothing is.
FURNITURE_MIN_PAGES = 4

FURNITURE_EDGE_LINES = 2

FURNITURE_RATIO = 0.2

# What joins two pages into one document text. Read as a paragraph break by every splitter.
PAGE_SEPARATOR = "\n\n"

# Docling, every chunker's parser: the reports carry a text layer, so OCR stays off; the device
# is Docling's choice of what the machine has (MPS here, CPU in CI).
DOCLING_OCR = False
UPRIGHT_MIN_CHARS = 50  # a page printing fewer characters is never turned
UPRIGHT_SHARE = 0.5  # a page is turned when more of its characters than this sit sideways
UPRIGHT_TWIN_SHARE = 0.25  # a turned page still printing this share level is read twice

SPREAD_MIN_WIDTH = 1100.0  # points: a page this wide may be two printed pages side by side
SPREAD_MIN_RATIO = 1.2  # and at least this many times wider than tall
SPREAD_EDGE = 0.1  # share of the height, top and bottom, where page numbers print
SPREAD_REACH = 20.0  # points a drawing runs past the middle on both sides to cross it
SPREAD_BACKGROUND = 0.9  # a drawing this share of the width, and taller than a band, is background
SPREAD_BAND_MAX = 60.0  # points: a shape taller than this is not a line or a row's band
SPREAD_LINE_MIN = 25.0  # points: a shorter drawn line is no row line
SPREAD_LINE_GAP = 4.0  # points: row lines closer than this are one
SPREAD_LEVEL = 1.0  # points: row lines of the two halves this close print level
SPREAD_CELL_GAP = 8.0  # points between two words of different cells
SPREAD_NAMED = 0.5  # a column naming more of its rows than this is a label column

DOCLING_DEVICE = "auto"

DOCLING_QUEUE_MAX_SIZE = 8  # pages held between Docling's pipeline stages; its 100 outgrew 16 GB

# The background refresh of migrated parses (`scripts/cache_refresh.py`).
REFRESH_PAUSE_S = 30.0  # seconds between two PDFs, so a day's work keeps the machine
REFRESH_NICE = 10  # the worker's niceness: yields to the day's work, full speed when idle
REFRESH_FLOAT_TOLERANCE = 1e-3  # points: two parses' boxes this close are the same box

# Fonts drawing ₹ on a keyboard key, by family, and the keys each draws it on; nothing else maps.
PDF_RUPEE_KEYS: dict[str, str] = {
    "ITFRupee": "CDEHIJKL",
    "IndianRupee": "`",
    "Rupee": "`",
    "RupeeForadian": "`",
}

VERIFY_LINE_GAP = 0.5  # a word this many line heights below a line's middle starts the next line

VERIFY_BAND_MIN_SHARE = 0.15  # a figure column prints on at least this share of figure lines

VERIFY_WRAP_GAP = 2.6  # a label wraps onto a line at most this many line heights below
FILED_READER = "line_rows"  # how a filed PDF's tables are re-rowed: "line_rows" or "tables"

# Reading a table from its printed words (`tables`): the gaps that decide lines, columns, wraps and
# nesting, in line heights or points.
TABLE_LINE_GAP = 0.5  # a word this many line heights below a line's middle starts the next line
TABLE_RAISED_SIZE = 0.8  # of its line's type size: a character printed smaller may be raised
TABLE_RAISED_LIFT = 0.15  # of its line's type size: a small character this far up is raised
TABLE_BAND_GAP = 4.0  # figures whose right edges sit this close in points print in one column
TABLE_BAND_MIN_LINES = 2  # a figure column prints on at least this many lines
TABLE_RULE_THICK = 2.5  # points: a drawn shape thinner than this is a rule, thicker an area
TABLE_RULE_MIN = 6.0  # points: a rule shorter than this is a mark, not a line
TABLE_RULE_JOIN = 1.0  # points: rules along one line this close joined into one
TABLE_FILL_MIN = 3.0  # points: a shaded area is wider and taller than this
TABLE_FILL_BEHIND = 2.0  # points: a shaded area this near the whole table's edges is background
TABLE_GAP_SLACK = 1.5  # points: a drawn line this far past a gap's text still lies in the gap
TABLE_EXIT_LINE_SHADED = 4.0  # header to body: a drawn line where the shading changes
TABLE_EXIT_LINE_FONT = 4.0  # header to body: a drawn line under header-styled text
TABLE_EXIT_SECTION = 3.0  # header to body: a section row after the last column heading
TABLE_SPLIT_VALUE_COST = 0.5  # header to body: each unlabelled header-styled value row kept
TABLE_EXIT_LINE = 2.0  # header to body: a drawn line, in a table printing in one style only
TABLE_STATE_STEPS = 200  # edges the search tries per table before giving up
TABLE_RUNNING_LINES = 3  # lines at a page's top and foot where its running heads may print
TABLE_TITLE_WORDS = 12  # a line of more words above a table is prose, not its title
TABLE_TITLE_REACH = 40.0  # points above a page's first table its title prints within
TABLE_TITLE_SIDE = 40.0  # points either side of a table's box its title may start or end
EVAL_WORKERS = 6  # processes a full table eval reads its PDFs in
TABLE_ROW_RULE_SHARE = 0.8  # of ruled groups printing values, printing one value line: row-ruled
TABLE_ROW_RULE_REACH = (
    4.0  # points: a rule splitting rows starts at most this far right of their text
)
TABLE_ROW_RULE_MIN = 3  # ruled groups printing values a table needs to be read as row-ruled
TABLE_COLUMN_BREAK_MIN = 3  # row rules a break must recur on to part columns
TABLE_GUTTER_SHARE = (
    0.1  # a column gutter: an x-range at most this share of body lines print across
)
TABLE_LABEL_GUTTER_MIN = 0.5  # in line heights: a table printing no value ends its labels at one
TABLE_GUTTER_MIN_CHARS = (
    1.5  # in median character widths: a narrower gap in a drawn part is a word space
)
TABLE_HEADER_RANGE_MIN_CHARS = (
    1.0  # in median character widths: a narrower range between header words lets no line through
)
TABLE_SPAN_VETO_SHARE = 0.5  # of lines printing both sides of a gap, binding across it: no gutter
TABLE_PHRASE_GAP = 1.5  # in line heights: a wider gap inside a line separates columns
TABLE_INDENT_STEP = 6.0  # points of indent that put one row under another
TABLE_SAME_INDENT = 1.5  # points within which two lines start at one indent
TABLE_RANK_GRID = 3.0  # indents are compared on a grid this many points wide
TABLE_TEXT_SHARE = 0.5  # a table printing a value on fewer of its labelled rows is read as text
TABLE_SERIAL_MIN_LINES = 2  # body lines printing a serial number make a serial column

# Section search (`sections`): how many chunks the keyed search hands on, and how many of the rows
# they print come back once the reranker has read each.
SECTION_CHUNKS = 5
SECTION_ROWS = 5
