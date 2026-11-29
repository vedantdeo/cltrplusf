"""GriTS, grid table similarity: two tables compared as grids of cells by their topology (the rows
and columns each cell spans) and their text, each as an F-score over the best alignment of rows and
of columns (Smock, Pesala and Abraham, arXiv 2203.12555).

Copied from microsoft/table-transformer, `src/grits.py` at commit ef21069, under its MIT licence:

    MIT License. Copyright (c) Microsoft Corporation.
    Permission is hereby granted, free of charge, to any person obtaining a copy of this software
    and associated documentation files (the "Software"), to deal in the Software without
    restriction, including without limitation the rights to use, copy, modify, merge, publish,
    distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the
    Software is furnished to do so, subject to the following conditions: The above copyright
    notice and this permission notice shall be included in all copies or substantial portions of
    the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A
    PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE
    LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
    OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
    DEALINGS IN THE SOFTWARE.

Changed from the original: typed; `iou` in plain Python, as PyMuPDF's `Rect` computed it
(intersection over the bounding hull); the HTML parser and the helpers for a model's raw boxes left
out. Free of internal imports, so it can be lifted out unchanged.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Sequence
from difflib import SequenceMatcher
from typing import TypedDict, cast

import numpy as np
import numpy.typing as npt

Grid = npt.NDArray[np.object_]
Rewards = dict[tuple[int, ...], float]
Box = Sequence[float]


class Cell(TypedDict):
    """A table cell: the grid rows and columns it covers, and its text."""

    row_nums: list[int]
    column_nums: list[int]
    cell_text: str


def compute_fscore(
    num_true_positives: float, num_true: int, num_positives: int
) -> tuple[float, float, float]:
    """F-score, precision and recall. Precision is 1 with no predicted instances, recall 1 with
    no true instances, and the F-score 0 when either is 0."""
    precision = num_true_positives / num_positives if num_positives > 0 else 1
    recall = num_true_positives / num_true if num_true > 0 else 1
    fscore = 2 * precision * recall / (precision + recall) if precision + recall > 0 else 0
    return fscore, precision, recall


def initialize_DP(  # noqa: N802 (the original's name)
    sequence1_length: int, sequence2_length: int
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    scores = np.zeros((sequence1_length + 1, sequence2_length + 1))
    pointers = np.zeros((sequence1_length + 1, sequence2_length + 1))
    for seq1_idx in range(1, sequence1_length + 1):
        pointers[seq1_idx, 0] = -1
    for seq2_idx in range(1, sequence2_length + 1):
        pointers[0, seq2_idx] = 1
    return scores, pointers


def traceback(pointers: npt.NDArray[np.float64]) -> tuple[list[int], list[int]]:
    """The aligned indices of two sequences, from the pointers: -1 up, 1 left, 0 diagonal."""
    seq1_idx = pointers.shape[0] - 1
    seq2_idx = pointers.shape[1] - 1
    aligned1: list[int] = []
    aligned2: list[int] = []
    while not (seq1_idx == 0 and seq2_idx == 0):
        if pointers[seq1_idx, seq2_idx] == -1:
            seq1_idx -= 1
        elif pointers[seq1_idx, seq2_idx] == 1:
            seq2_idx -= 1
        else:
            seq1_idx -= 1
            seq2_idx -= 1
            aligned1.append(seq1_idx)
            aligned2.append(seq2_idx)
    return aligned1[::-1], aligned2[::-1]


def align_1d(
    sequence1: Sequence[tuple[int, int]],
    sequence2: Sequence[tuple[int, int]],
    reward_lookup: Rewards,
) -> float:
    """The best alignment score of two sequences of grid positions, rewards looked up."""
    scores, pointers = initialize_DP(len(sequence1), len(sequence2))
    for seq1_idx in range(1, len(sequence1) + 1):
        for seq2_idx in range(1, len(sequence2) + 1):
            reward = reward_lookup[sequence1[seq1_idx - 1] + sequence2[seq2_idx - 1]]
            diag_score = scores[seq1_idx - 1, seq2_idx - 1] + reward
            skip_seq2_score = scores[seq1_idx, seq2_idx - 1]
            skip_seq1_score = scores[seq1_idx - 1, seq2_idx]
            max_score = max(diag_score, skip_seq1_score, skip_seq2_score)
            scores[seq1_idx, seq2_idx] = max_score
            if diag_score == max_score:
                pointers[seq1_idx, seq2_idx] = 0
            elif skip_seq1_score == max_score:
                pointers[seq1_idx, seq2_idx] = -1
            else:
                pointers[seq1_idx, seq2_idx] = 1
    return float(scores[-1, -1])


def align_2d_outer(
    true_shape: tuple[int, ...], pred_shape: tuple[int, ...], reward_lookup: Rewards
) -> tuple[list[int], list[int], float]:
    """The best alignment of two sequences of rows, a pair of rows rewarded by their own best
    1D alignment."""
    scores, pointers = initialize_DP(true_shape[0], pred_shape[0])
    for row_idx in range(1, true_shape[0] + 1):
        for col_idx in range(1, pred_shape[0] + 1):
            reward = align_1d(
                [(row_idx - 1, tcol) for tcol in range(true_shape[1])],
                [(col_idx - 1, prow) for prow in range(pred_shape[1])],
                reward_lookup,
            )
            diag_score = scores[row_idx - 1, col_idx - 1] + reward
            same_row_score = scores[row_idx, col_idx - 1]
            same_col_score = scores[row_idx - 1, col_idx]
            max_score = max(diag_score, same_col_score, same_row_score)
            scores[row_idx, col_idx] = max_score
            if diag_score == max_score:
                pointers[row_idx, col_idx] = 0
            elif same_col_score == max_score:
                pointers[row_idx, col_idx] = -1
            else:
                pointers[row_idx, col_idx] = 1
    aligned_true, aligned_pred = traceback(pointers)
    return aligned_true, aligned_pred, float(scores[-1, -1])


def factored_2dmss(
    true_cell_grid: Grid, pred_cell_grid: Grid, reward_function: Callable[[object, object], float]
) -> tuple[float, float, float, float]:
    """Factored two-dimensional most similar substructures: rows and columns aligned apart, a
    polynomial heuristic for the NP-hard 2D-MSS. F-score, precision, recall and an upper bound."""
    rewards: Rewards = {}
    transposed: Rewards = {}
    for trow, tcol, prow, pcol in itertools.product(
        range(true_cell_grid.shape[0]),
        range(true_cell_grid.shape[1]),
        range(pred_cell_grid.shape[0]),
        range(pred_cell_grid.shape[1]),
    ):
        reward = reward_function(true_cell_grid[trow, tcol], pred_cell_grid[prow, pcol])
        rewards[(trow, tcol, prow, pcol)] = reward
        transposed[(tcol, trow, pcol, prow)] = reward
    num_pos = pred_cell_grid.shape[0] * pred_cell_grid.shape[1]
    num_true = true_cell_grid.shape[0] * true_cell_grid.shape[1]
    true_rows, pred_rows, row_score = align_2d_outer(
        true_cell_grid.shape[:2], pred_cell_grid.shape[:2], rewards
    )
    true_cols, pred_cols, col_score = align_2d_outer(
        true_cell_grid.shape[:2][::-1], pred_cell_grid.shape[:2][::-1], transposed
    )
    upper_bound, _, _ = compute_fscore(min(row_score, col_score), num_pos, num_true)
    matched = 0.0
    for true_row, pred_row in zip(true_rows, pred_rows, strict=True):
        for true_col, pred_col in zip(true_cols, pred_cols, strict=True):
            matched += rewards[(true_row, true_col, pred_row, pred_col)]
    fscore, precision, recall = compute_fscore(matched, num_true, num_pos)
    return fscore, precision, recall, upper_bound


def lcs_similarity(string1: object, string2: object) -> float:
    """Twice the longest common subsequence's length over both strings' lengths; 1 when both are
    empty."""
    a, b = str(string1), str(string2)
    if len(a) == 0 and len(b) == 0:
        return 1
    s = SequenceMatcher(None, a, b)
    lcs = "".join(a[block.a : block.a + block.size] for block in s.get_matching_blocks())
    return 2 * len(lcs) / (len(a) + len(b))


def iou(bbox1: object, bbox2: object) -> float:
    """Intersection over the bounding hull of two boxes, as PyMuPDF's `Rect` gave it."""
    a = [float(v) for v in cast(Box, bbox1)]
    b = [float(v) for v in cast(Box, bbox2)]
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    inter = width * height if width > 0 and height > 0 else 0.0
    hull = (max(a[2], b[2]) - min(a[0], b[0])) * (max(a[3], b[3]) - min(a[1], b[1]))
    return inter / hull if hull > 0 else 0


def cells_to_grid(cells: Sequence[Cell]) -> list[list[object]]:
    """A matrix of the cells' text, each cell's text in every grid position it covers."""
    if len(cells) == 0:
        return [[]]
    num_rows = max(max(cell["row_nums"]) for cell in cells) + 1
    num_columns = max(max(cell["column_nums"]) for cell in cells) + 1
    grid: list[list[object]] = [[0.0] * num_columns for _ in range(num_rows)]
    for cell in cells:
        for row_num in cell["row_nums"]:
            for column_num in cell["column_nums"]:
                grid[row_num][column_num] = cell["cell_text"]
    return grid


def cells_to_relspan_grid(cells: Sequence[Cell]) -> list[list[object]]:
    """A matrix of each grid position's relative span: the box of the cell covering it, in grid
    units from that position ([0, 0, 1, 1] for a cell spanning nothing)."""
    if len(cells) == 0:
        return [[]]
    num_rows = max(max(cell["row_nums"]) for cell in cells) + 1
    num_columns = max(max(cell["column_nums"]) for cell in cells) + 1
    grid: list[list[object]] = [[0.0] * num_columns for _ in range(num_rows)]
    for cell in cells:
        top, left = min(cell["row_nums"]), min(cell["column_nums"])
        bottom, right = max(cell["row_nums"]) + 1, max(cell["column_nums"]) + 1
        for row_num in cell["row_nums"]:
            for column_num in cell["column_nums"]:
                grid[row_num][column_num] = [
                    left - column_num,
                    top - row_num,
                    right - column_num,
                    bottom - row_num,
                ]
    return grid


def grits_top(true_grid: Grid, pred_grid: Grid) -> tuple[float, float, float, float]:
    """GriTS_Top from two matrices of relative spans (`cells_to_relspan_grid`)."""
    return factored_2dmss(true_grid, pred_grid, reward_function=iou)


def grits_con(true_grid: Grid, pred_grid: Grid) -> tuple[float, float, float, float]:
    """GriTS_Con from two matrices of cell text (`cells_to_grid`)."""
    return factored_2dmss(true_grid, pred_grid, reward_function=lcs_similarity)
