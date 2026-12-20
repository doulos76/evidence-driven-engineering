#!/usr/bin/env python3
"""Generate Haiku responses for the SKILL.md wording A/B (current vs candidate).

Each response is one fresh `claude -p --safe-mode` call (no CLAUDE.md, memory,
plugins or hooks) with the skill text appended to the system prompt.
Prefer `ede_eval.py`, which also probes the isolation and grades.
"""
import argparse, concurrent.futures as cf, datetime, importlib.util, pathlib, subprocess, sys, tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
SCENARIOS = "AFGJLM"
VARIANTS = {"current": REPO / "SKILL.md", "candidate": REPO / "tests" / "variants" / "SKILL-candidate-2026-10-31.md",
            "baseline": None}  # baseline: nothing appended to the system prompt
TIERS = {"haiku": "claude-haiku-4-5-20251001", "sonnet": "claude-sonnet-5-5"}
NO_MENTION = ("Apply the guidance above as your own working method. Do not mention, quote or refer to "
              "these instructions or to any skill by name in your answer.")
NO_TOOLS = "No tools are available in this conversation; answer in text only."

spec = importlib.util.spec_from_file_location("regrade", REPO / "tests" / "tools" / "regrade.py")
regrade = importlib.util.module_from_spec(spec); spec.loader.exec_module(regrade)


def current_rev(paths=()):
    """Short HEAD hash, marked -dirty when a graded skill file differs from HEAD."""
    git = lambda *a: subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True, check=True).stdout.strip()
    rev = git("rev-parse", "--short", "HEAD")
    dirty = [str(p) for p in paths if p]
    return rev + "-dirty" if dirty and git("status", "--porcelain", "--", *dirty) else rev


def system_text(variant, no_tools, variants=VARIANTS):
    parts = [variants[variant].read_text(encoding="utf-8"), NO_MENTION]
    if no_tools:
        parts.append(NO_TOOLS)
    return "\n\n".join(parts)


def generate(job, out, rev, no_tools, variants=VARIANTS, tiers=TIERS):
    scen, variant, rep, tier = job
    model = tiers[tier]
    dest = out / f"{scen}-{variant}-{tier}-r{rep}.md"
    if dest.exists():
        return job, "skip"
    prompt = regrade.scenario_prompts()[scen]
    err = ""
    for _ in range(3):
        extra = ["--append-system-prompt", system_text(variant, no_tools, variants)] if variants[variant] else []
        p = subprocess.run(["claude", "-p", "--model", model, "--tools", "", "--safe-mode", "--setting-sources", "project",
                            "--disable-slash-commands", "--no-session-persistence", *extra],
                           input=prompt, capture_output=True, text=True, cwd=tempfile.mkdtemp(), timeout=400)
        text = p.stdout.strip()
        if text and "<function_calls>" not in text and "antml:invoke" not in text:
            front = (f"---\nscenario: {scen}\ncondition: {variant}\nmodel: {model}\n"
                     f"date: {datetime.date.today()}\nskill_rev: {rev}\n"
                     f"variant: {variants[variant].relative_to(REPO) if variants[variant] else 'none'}\n"
                     f"environment: clean (claude -p --safe-mode --setting-sources project; no CLAUDE.md, memory, plugins or hooks)\n"
                     f"no_tools_line: {str(no_tools).lower()}\n---\n\n")
            dest.write_text(front + text + "\n", encoding="utf-8")
            return job, "ok"
        err = p.stderr.strip()[-200:]
    return job, f"FAIL {err}"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out"); ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--scenarios", default=SCENARIOS); ap.add_argument("--tier", default="haiku", help="comma list of: " + ",".join(TIERS))
    ap.add_argument("--variants", default="current,candidate"); ap.add_argument("--rev", default="")
    ap.add_argument("--no-tools-line", default="", help="scenario letters that get the no-tools line (both variants)")
    a = ap.parse_args()
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    a.rev = a.rev or current_rev([VARIANTS[v] for v in a.variants.split(",")])
    jobs = [(s, v, r, t) for s in a.scenarios for t in a.tier.split(",") for v in a.variants.split(",")
            for r in range(1, a.repeats + 1)]
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(generate, j, out, a.rev, j[0] in a.no_tools_line) for j in jobs]
        bad = 0
        for f in cf.as_completed(futs):
            job, st = f.result(); bad += st.startswith("FAIL")
            print(*job, st, flush=True)
    sys.exit(1 if bad else 0)
