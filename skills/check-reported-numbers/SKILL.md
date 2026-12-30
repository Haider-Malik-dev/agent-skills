---
name: check-reported-numbers
description: Trace every score, percentage and measurement in a README, model card, report or post back to the result file it came from, and list the ones with no source. Use this before publishing or updating any text that quotes metrics or benchmark results, after rerunning an evaluation, and whenever someone asks whether the numbers in a document are right, current or real, even if they only say "check the README".
---

# Check reported numbers

Numbers in a README go stale quietly. The evaluation is rerun, one table is updated, and the
sentence three paragraphs down still quotes the old score. This skill compares the text with the
files the numbers came from.

## Steps

1. Find the result files: JSON, CSV or logs written by the evaluation itself. If the project has
   none, say so and offer to have the evaluation write one. Without them nothing can be checked.
2. If the code or data changed after the result files were written, rerun the evaluation first
   when that is cheap. If it costs money or takes long, ask before running it. Matching a
   document to an outdated file proves nothing.
3. Run the script from the project's root:

   ```bash
   python <skill folder>/scripts/check_numbers.py README.md --results reports/*.json reports/*.csv
   ```

   It lists each decimal and percentage with the result entry it matches, allowing for rounding
   and for 0.91 written as 91%. Add `--all` to include whole numbers. Exit code 1 means at least
   one number has no source.
4. Go through the `NO SOURCE` lines. Each is one of three things:
   - **Stale or mistyped.** Correct it from the result file.
   - **Derived**, such as a difference between two scores. Recompute it and show the sum.
   - **From elsewhere**, such as a price or a figure from a paper. Check that the text says where
     it comes from. If the check runs in CI, accept it there with `--known 0.25 4.5%`. Never do that
     for a score of this project.
5. Read the matched lines too. The script only knows that the value exists somewhere in the
   results. It cannot tell whether the sentence credits it to the right model, split or metric,
   and this is where the damaging mistakes are. The path it prints is there for that comparison.

## Reporting back

List what was wrong as old value, new value and source file. Then list the numbers that still
have no source, so the user can decide whether to back them up or drop them. Do not remove a
claim without asking, and never adjust a result file to fit the text.

If a comparison rests on a small test set, mention its size next to it. A two-question lead out of
thirty is easy to read as a finding.
