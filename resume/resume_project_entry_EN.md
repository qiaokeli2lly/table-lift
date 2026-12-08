# Resume Entry (English)

## Project

**Table-Lift — A Six-Stage Pipeline for Complex Table Understanding**
Personal project / competition entry · 2026.11 – 2026.12
Python · PyMuPDF · OpenPyXL · Alibaba Cloud Bailian (Qwen-VL)

## Bullets (pick 3–4)

- Built a six-stage table-understanding pipeline (intake → grid → model → query → structure → delivery) over **90 real business documents and 908 questions** (financial statements, customs declarations, QC reports, schedules); 182 modules / ~34k lines of Python; fully automatic answers with **zero blanks**, scoring **77.3/100** on the official automated grader.
- Made a **Grid object** the first-class abstraction so that weak borders, cross-page tables, nested headers and merged cells are handled uniformly; merges are stored as “top-left + rowspan/colspan”, and structural answers are validated against invariants (`row+rowspan ≤ row_count`, `col+colspan ≤ col_count`) — **0 out-of-bounds cells, 0 invalid JSON**.
- Used the table’s **own arithmetic constraints** (totals = sum of parts, variance = closing − opening, ratio = part/whole) as free labels to self-check cell reads, turning silent row/column misreads into detectable errors; whole-file manual audits (a 28-question schedule, a 26-question bad-debt note, an 11-question balance sheet) matched the source documents question by question.
- Set up a **family-level single-variable experiment loop with a regression gate**: file-level holdout, one convention changed at a time (language of answers, empty-value representation, percent formatting), and the grader’s total score as the only judge. This surfaced the rule that *content-level edits barely move the score while convention-level edits do*, and let a harmful 18-change batch be rolled back before it cost points.

## One-liner

> A 908-question pipeline that treats tables as objects rather than images: structure evidence plus arithmetic constraints turn “vision guessing” into explainable cell reads — 77.3/100, fully automated.

## Tech

`Python` `PyMuPDF` `OpenPyXL` `NumPy` `Pillow` `Qwen-VL / Qwen-OCR (Alibaba Cloud)` `rule engine` `regression testing`
