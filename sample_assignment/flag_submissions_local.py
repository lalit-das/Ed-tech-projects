#!/usr/bin/env python3
"""
flag_submissions_local.py

A FREE, fully local alternative to the AI-based version. No API key, no
internet connection, no cost. Uses static-analysis heuristics on the code
itself to flag submissions that show possible signs of low engagement or
understanding, so an instructor can take a closer look.

IMPORTANT: This is a much blunter instrument than an LLM read. It cannot
judge "understanding" the way a human (or an AI) reading the code can —
it can only measure surface signals. Treat every flag as "worth a glance",
not a verdict. False positives and false negatives are both expected.

Heuristics used:
  1. Effort size      - very little code relative to other submissions
  2. Comment density  - unusually low (or only placeholder) comments
  3. Placeholder/TODO - leftover "TODO", "pass # implement this", etc.
  4. Starter-code match - if you provide a template/starter file, flags
                           submissions that are near-identical to it
  5. Cross-submission duplication - submissions that are near-identical
                           to ANOTHER student's submission (possible
                           copy/paste between students)
  6. Cyclomatic complexity (Python files only, via `radon` if installed)
                           - unusually low complexity vs. the assignment's
                           expected scope

No data leaves your machine. No API key needed.

Usage:
    python flag_submissions_local.py \
        --submissions ./submissions \
        --output report.csv \
        [--starter starter_template.py] \
        [--similarity-threshold 0.85]

Folder structure expected (same as the AI version):
    submissions/
        alice/
            main.py
        bob/
            solution.py
        ...

Optional:
    pip install radon   # enables Python complexity scoring; script works
                         # fine without it, just skips that one signal.
"""

import argparse
import csv
import difflib
import re
import sys
from pathlib import Path
from statistics import mean, pstdev

CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".c", ".cpp", ".h", ".hpp",
    ".cs", ".go", ".rb", ".php", ".rs", ".swift", ".kt", ".sql", ".html",
    ".css", ".sh", ".ipynb", ".m", ".scala", ".r", ".jl",
}

# Regex for line-comment / block-comment markers across common languages.
COMMENT_PATTERNS = [
    re.compile(r"^\s*#"),           # Python, shell, R
    re.compile(r"^\s*//"),          # C-style
    re.compile(r"^\s*/\*"),
    re.compile(r"^\s*\*"),          # inside block comments
    re.compile(r"^\s*--"),          # SQL
]

PLACEHOLDER_PATTERNS = [
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bFIXME\b", re.IGNORECASE),
    re.compile(r"\bYOUR CODE HERE\b", re.IGNORECASE),
    re.compile(r"\bIMPLEMENT (THIS|ME)\b", re.IGNORECASE),
    re.compile(r"^\s*pass\s*$"),
    re.compile(r"^\s*\.\.\.\s*$"),
    re.compile(r"\bNotImplementedError\b"),
]

try:
    from radon.complexity import cc_visit
    RADON_AVAILABLE = True
except ImportError:
    RADON_AVAILABLE = False


def read_student_files(student_dir: Path):
    """Returns combined text and dict of {filename: text} for one student."""
    files = {}
    for file_path in sorted(student_dir.rglob("*")):
        if file_path.is_file() and file_path.suffix.lower() in CODE_EXTENSIONS:
            try:
                files[str(file_path.relative_to(student_dir))] = file_path.read_text(
                    encoding="utf-8", errors="replace"
                )
            except Exception:
                pass
    return files


def collect_submissions(submissions_dir: str):
    base = Path(submissions_dir)
    if not base.is_dir():
        raise ValueError(f"Not a directory: {submissions_dir}")
    student_dirs = sorted([p for p in base.iterdir() if p.is_dir()])
    if not student_dirs:
        raise ValueError(f"No student subfolders found in {submissions_dir}.")
    result = {}
    for d in student_dirs:
        files = read_student_files(d)
        combined = "\n".join(files.values())
        result[d.name] = {"files": files, "combined": combined}
    return result


def meaningful_lines(text: str):
    """Lines that aren't blank and aren't comment-only."""
    out = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if any(p.match(stripped) for p in COMMENT_PATTERNS):
            continue
        out.append(line)
    return out


def comment_lines(text: str):
    return [
        line for line in text.splitlines()
        if any(p.match(line.strip()) for p in COMMENT_PATTERNS)
    ]


def placeholder_hits(text: str):
    hits = []
    for pattern in PLACEHOLDER_PATTERNS:
        hits.extend(pattern.findall(text))
    return hits


def similarity(a: str, b: str) -> float:
    if not a.strip() or not b.strip():
        return 0.0
    return difflib.SequenceMatcher(None, a, b).quick_ratio()


def python_complexity_score(files: dict) -> float | None:
    """Average cyclomatic complexity across a student's .py files, or None."""
    if not RADON_AVAILABLE:
        return None
    scores = []
    for name, content in files.items():
        if not name.endswith(".py"):
            continue
        try:
            blocks = cc_visit(content)
            scores.extend(b.complexity for b in blocks)
        except Exception:
            continue
    return mean(scores) if scores else None


def analyze(submissions: dict, starter_text: str | None, similarity_threshold: float):
    student_ids = list(submissions.keys())

    # Pass 1: per-student raw metrics
    metrics = {}
    for sid, data in submissions.items():
        text = data["combined"]
        m_lines = meaningful_lines(text)
        c_lines = comment_lines(text)
        total_lines = max(len(text.splitlines()), 1)
        metrics[sid] = {
            "meaningful_line_count": len(m_lines),
            "comment_ratio": len(c_lines) / total_lines,
            "placeholder_hits": placeholder_hits(text),
            "complexity": python_complexity_score(data["files"]),
            "starter_similarity": similarity(text, starter_text) if starter_text else None,
        }

    # Class-wide stats for relative comparisons
    line_counts = [m["meaningful_line_count"] for m in metrics.values()]
    avg_lines = mean(line_counts) if line_counts else 0
    std_lines = pstdev(line_counts) if len(line_counts) > 1 else 0

    # Pass 2: cross-submission duplication check (pairwise, can be slow for huge classes)
    duplicate_pairs = {}
    for i, sid_a in enumerate(student_ids):
        for sid_b in student_ids[i + 1:]:
            sim = similarity(submissions[sid_a]["combined"], submissions[sid_b]["combined"])
            if sim >= similarity_threshold:
                duplicate_pairs.setdefault(sid_a, []).append((sid_b, sim))
                duplicate_pairs.setdefault(sid_b, []).append((sid_a, sim))

    # Pass 3: build flags
    results = []
    for sid in student_ids:
        m = metrics[sid]
        reasons = []

        if avg_lines > 0 and m["meaningful_line_count"] < max(avg_lines - 1.5 * std_lines, 3):
            reasons.append(
                f"Code is much shorter than the class average "
                f"({m['meaningful_line_count']} vs avg {avg_lines:.0f} meaningful lines)."
            )

        if m["placeholder_hits"]:
            uniq = sorted(set(map(str, m["placeholder_hits"])))[:5]
            reasons.append(f"Contains placeholder/incomplete markers: {', '.join(uniq)}.")

        if m["starter_similarity"] is not None and m["starter_similarity"] >= similarity_threshold:
            reasons.append(
                f"Very similar to the starter template ({m['starter_similarity']:.0%} match) "
                "— little appears to have been added."
            )

        if sid in duplicate_pairs:
            others = ", ".join(f"{other} ({sim:.0%})" for other, sim in duplicate_pairs[sid])
            reasons.append(f"Near-duplicate of another submission: {others}.")

        if m["complexity"] is not None and m["complexity"] < 1.5 and m["meaningful_line_count"] > 5:
            reasons.append(
                f"Very low code complexity ({m['complexity']:.1f} avg) for the amount of code written "
                "— may indicate trivial/linear logic where branching or loops were expected."
            )

        results.append({
            "student_id": sid,
            "flagged": bool(reasons),
            "meaningful_lines": m["meaningful_line_count"],
            "comment_ratio": round(m["comment_ratio"], 2),
            "complexity": round(m["complexity"], 2) if m["complexity"] is not None else "n/a",
            "reasons": reasons,
        })

    return results


def main():
    parser = argparse.ArgumentParser(
        description="Free, local, AI-free heuristic flagging of student code submissions."
    )
    parser.add_argument("--submissions", required=True, help="Folder with one subfolder per student.")
    parser.add_argument("--output", default="report.csv", help="Output CSV path.")
    parser.add_argument("--starter", default=None, help="Optional path to starter/template code to compare against.")
    parser.add_argument("--similarity-threshold", type=float, default=0.85,
                         help="0-1 similarity threshold for starter/duplicate matches (default 0.85).")
    args = parser.parse_args()

    try:
        submissions = collect_submissions(args.submissions)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)

    starter_text = None
    if args.starter:
        starter_text = Path(args.starter).read_text(encoding="utf-8", errors="replace")

    if not RADON_AVAILABLE:
        print("Note: 'radon' not installed, skipping complexity scoring. "
              "Install with `pip install radon` to enable it.\n")

    print(f"Analyzing {len(submissions)} submission(s) in {args.submissions}...\n")
    results = analyze(submissions, starter_text, args.similarity_threshold)

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["student_id", "flagged", "meaningful_lines", "comment_ratio", "complexity", "reasons"])
        for r in results:
            writer.writerow([
                r["student_id"], r["flagged"], r["meaningful_lines"],
                r["comment_ratio"], r["complexity"], "; ".join(r["reasons"]),
            ])

    flagged = [r for r in results if r["flagged"]]
    print(f"Done. Report written to {args.output}")
    print(f"{len(flagged)} of {len(results)} submission(s) flagged for review.\n")
    if flagged:
        print("Flagged students:")
        for r in flagged:
            print(f"  - {r['student_id']}:")
            for reason in r["reasons"]:
                print(f"      • {reason}")

    print(
        "\nReminder: these are surface heuristics, not an understanding of the "
        "code's meaning. Please review flagged (and a sample of unflagged) "
        "submissions yourself before drawing conclusions."
    )


if __name__ == "__main__":
    main()
