# results

Outputs of this skill on the **synthetic corpus** in `bench/cases/`, produced by
`python src/reproduce.py`. One directory per case.

These are run evidence, not answers to any task case: the five inputs are pages I
authored (`bench/make_cases.py`), and the ground truth used to judge them is authored
alongside them. They are here so a reviewer can see what the parser actually emits —
`result.json`, the reading-order `text.md`, the `sections.json` tree, and any table grids.

The official cases are supplied by the evaluation platform at run time and are not
reproduced, cached, or pre-answered anywhere in this repository.
