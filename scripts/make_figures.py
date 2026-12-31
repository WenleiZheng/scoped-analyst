"""Draw the README figure from the results recorded in docs/.

Run: python scripts/make_figures.py (needs matplotlib).
"""

import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
BLUE, GREY = "#257de0", "#c4c4c4"
INK, MUTED = "#191919", "#666666"
plt.rcParams.update({"font.size": 11, "text.color": INK, "axes.labelcolor": MUTED,
                     "xtick.color": MUTED, "ytick.color": INK})


# Short names for the rows of the mutation table in docs/decisions.md.
SHORT = {"set_config": "set_config open to all", "INHERIT": "login inherits agent roles",
         "Team and self": "team/self see whole org", "Row-level security": "row security off",
         "Every column": "all columns granted"}


def table_rows(text, heading):
    """Cells of the first table under `heading`, without the header rows."""
    section = text.split(heading, 1)[1]
    table = re.search(r"(?:^\|.*\n)+", section, re.MULTILINE).group()
    return [[c.strip().strip("*") for c in line.strip("|").split("|")]
            for line in table.splitlines()[2:]]


def mutations():
    text = (ROOT / "docs" / "decisions.md").read_text()
    total = int(re.search(r"Last run: [\d-]+, (\d+) tests", text).group(1))
    rows = []
    for change, failed, _ in table_rows(text, "## Mutation check"):
        label = next(short for key, short in SHORT.items() if key in change)
        rows.append((label, int(failed)))
    return total, sorted(rows, key=lambda r: r[1])


def evals():
    """(label, cases, old prompt correct, new prompt correct after reading each answer)."""
    text = (ROOT / "docs" / "evals.md").read_text()
    rows = []
    for name, old, runner, read in table_rows(text, "## Second run"):
        label, cases = re.match(r"(.+) \((\d+)\)", name).groups()
        rows.append((label, int(cases), int(old), int(read), int(runner)))
    run = (ROOT / "evals" / "runs" / "2026-12-30-qwen2.5-7b.txt").read_text()
    score, cases = map(int, re.search(r"Score: (\d+)/(\d+)", run).groups())
    if (rows[-1][4], rows[-1][1]) != (score, cases):
        raise SystemExit("docs/evals.md and the committed run disagree")
    return rows


def main():
    total, rows = mutations()
    cases = evals()
    fig, (left, right) = plt.subplots(1, 2, figsize=(11.5, 4.2),
                                      gridspec_kw={"width_ratios": [1, 1.1]})
    y = range(len(rows))
    left.barh(list(y), [n for _, n in rows], color=BLUE, height=0.62)
    for i, (_, n) in enumerate(rows):
        left.text(n + 0.25, i, str(n), va="center", fontsize=10)
    left.set_yticks(list(y), [label for label, _ in rows])
    left.set_xlim(0, max(n for _, n in rows) * 1.15)
    left.set_xticks([])
    left.set_title(f"Each of five weakened database rules\nis caught by tests (of {total})",
                   loc="left", fontsize=12, fontweight="bold")
    left.spines[["top", "right", "bottom"]].set_visible(False)

    names = {"Answer cases": "answers", "Refusal cases": "refusals", "Total": "all"}
    for i, (_, n, old, new, _) in enumerate(cases):
        for shift, value, color, tag in ((-0.2, old, GREY, "old"), (0.2, new, BLUE, "new")):
            right.bar(i + shift, value / n, width=0.38, color=color,
                      label=f"{tag} prompt" if i == 0 else None)
            right.text(i + shift, value / n + 0.02, f"{value}/{n}", ha="center", fontsize=10)
    right.set_xticks(range(len(cases)), [names[c[0]] for c in cases])
    right.set_ylim(0, 1.25)
    right.set_yticks([])
    right.set_title("Local 7B model: a row-access note in the\nprompt moved errors, total unchanged",
                    loc="left", fontsize=12, fontweight="bold")
    right.legend(frameon=False, fontsize=10, ncols=2, loc="upper right")
    right.spines[["top", "right", "left"]].set_visible(False)
    for ax in (left, right):
        ax.tick_params(length=0)
    if cases[-1][2] != cases[-1][3]:
        raise SystemExit("totals changed: update the title")
    fig.tight_layout(w_pad=3)
    out = ROOT / "docs" / "results.png"
    out.parent.mkdir(exist_ok=True)
    fig.savefig(out, dpi=160, facecolor="white")


if __name__ == "__main__":
    main()
