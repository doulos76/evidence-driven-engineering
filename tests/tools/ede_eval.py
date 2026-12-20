#!/usr/bin/env python3
"""Run one EDE evaluation from a JSON config: probe, generate, grade, compare.

    python3 tests/tools/ede_eval.py run tests/configs/n-skill-vs-baseline.json
    python3 tests/tools/ede_eval.py run <config> --smoke   # one scenario, one repeat, one pass

Every model call uses `claude -p --safe-mode`, so no files have to be moved
aside and other sessions can stay open. --smoke exists to catch a broken
fixture or prompt before paying for the full run.
"""
import argparse, concurrent.futures as cf, datetime, importlib.util, json, pathlib, subprocess, sys, tempfile, time

TOOLS = pathlib.Path(__file__).resolve().parent
REPO = TOOLS.parents[1]
PROBE_MODEL = "claude-haiku-4-5-20251001"
PROBE = ("List every instruction block, memory file or skill you were given beyond the base system prompt, "
         "or reply with exactly the single word NONE.")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


gen, regrade = _load("gen_wording_ab"), _load("regrade")


def load_config(path):
    c = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    missing = {"name", "scenarios", "tiers", "variants", "repeats", "seed"} - set(c)
    if missing:
        raise ValueError(f"config is missing: {', '.join(sorted(missing))}")
    unknown = set(c["scenarios"]) - set(regrade.scenario_prompts())
    if unknown:
        raise ValueError(f"unknown scenarios: {', '.join(sorted(unknown))}")
    # Response file names are <scenario>-<variant>-<tier>-r<n>, split on "-" later.
    for key in ("tiers", "variants"):
        bad = [n for n in c[key] if "-" in n]
        if bad:
            raise ValueError(f"{key} names must not contain '-': {', '.join(bad)}")
    c["variants"] = {n: (REPO / p if p else None) for n, p in c["variants"].items()}
    for name, p in c["variants"].items():
        if p and not p.is_file():
            raise ValueError(f"variant {name}: no such file {p}")
    cmp_ = c.get("compare")
    if cmp_ and not {cmp_["base"], cmp_["cand"]} <= set(c["variants"]):
        raise ValueError("compare.base and compare.cand must be variant names")
    c.setdefault("no_tools_line", "")
    return c


def jobs_for(c, smoke):
    scens, tiers, repeats = c["scenarios"], list(c["tiers"]), c["repeats"]
    if smoke:
        scens, tiers, repeats = scens[:1], tiers[:1], 1
    return [(s, v, r, t) for s in scens for t in tiers for v in c["variants"] for r in range(1, repeats + 1)]


def stem(job):
    scen, variant, rep, tier = job
    return f"{scen}-{variant}-{tier}-r{rep}"


class Stage:
    """Times a stage so speed claims can rest on measurements."""

    def __init__(self, name, times):
        self.name, self.times = name, times

    def __enter__(self):
        print(f"== {self.name} ==", flush=True)
        self.start = time.monotonic()

    def __exit__(self, *exc):
        self.times[self.name] = round(time.monotonic() - self.start, 1)
        print(f"-- {self.name}: {self.times[self.name]}s", flush=True)


def probe():
    # Run from the repo: that is where the user CLAUDE.md and project memory would leak in.
    p = subprocess.run(["claude", "-p", "--model", PROBE_MODEL, "--tools", "", "--safe-mode",
                        "--setting-sources", "project", "--disable-slash-commands", "--no-session-persistence"],
                       input=PROBE, capture_output=True, text=True, cwd=REPO, timeout=400)
    reply = p.stdout.strip()
    if reply.strip(" .*`").upper() != "NONE":
        sys.exit(f"probe did not return NONE, so isolation is not confirmed:\n{reply}\n{p.stderr[-300:]}")
    print("NONE")


def run(a):
    c = load_config(a.config)
    work = pathlib.Path(a.work or tempfile.mkdtemp(prefix="ede-eval-"))
    if a.smoke:
        out = pathlib.Path(a.out) if a.out else work / "responses"
    else:
        out = pathlib.Path(a.out) if a.out else REPO / "tests" / "results" / "responses" / f"{datetime.date.today()}-{c['name']}"
    jobs = jobs_for(c, a.smoke)
    extra = {f.stem for f in out.glob("*.md")} - {stem(j) for j in jobs}
    if extra:
        sys.exit(f"{out} has responses this config does not produce: {', '.join(sorted(extra))}")
    out.mkdir(parents=True, exist_ok=True)
    gdir = work / "g"
    print(f"responses: {out}\nwork: {work}")
    times = {}

    with Stage("probe", times):
        probe()

    with Stage("generate", times):
        rev = gen.current_rev(c["variants"].values())
        with cf.ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(gen.generate, j, out, rev, j[0] in c["no_tools_line"], c["variants"], c["tiers"])
                    for j in jobs]
            bad = 0
            for f in cf.as_completed(futs):
                job, st = f.result(); bad += st.startswith("FAIL")
                print(stem(job), st, flush=True)
        if bad:
            sys.exit(f"{bad} generation(s) failed; rerun with --out {out} --work {work}")

    grade_variants = ["original"] if a.smoke else c.get("grade_variants", ["original", "stripped"])
    passes = ["p1"] if a.smoke else ["p1", "p2"]
    with Stage("grade", times):
        manifest = gdir / "manifest.json"
        before = manifest.read_text() if manifest.exists() else None
        regrade.cmd_prepare(argparse.Namespace(responses=str(out), out=str(gdir), seed=c["seed"]))
        # Grades are stored under blind IDs; a changed response set would reassign them.
        if before and before != manifest.read_text() and any((gdir / "grades").glob("*.json")):
            manifest.write_text(before)
            sys.exit(f"the response set changed since {work} was graded; use a new --work")
        for variant in grade_variants:
            for name in passes:
                regrade.cmd_grade(argparse.Namespace(out=str(gdir), variant=variant, name=name, limit=0))
        ids = json.loads(manifest.read_text())
        missing = [f"{v}-{n}-{rid}" for v in grade_variants for n in passes for rid in ids
                   if not (gdir / "grades" / f"{v}-{n}-{rid}.json").exists()]
        if missing:
            sys.exit(f"{len(missing)} grade(s) missing; rerun with --out {out} --work {work}")

    if a.smoke:
        print("== smoke scores (one pass, not a result) ==")
        for rid, name in sorted(ids.items(), key=lambda kv: kv[1]):
            d = json.loads((gdir / "grades" / f"original-p1-{rid}.json").read_text())
            print(f"{name}: S={sum(d['S'].values())} Q={sum(d['Q'].values())}")
    elif c.get("compare") and {"original", "stripped"} <= set(grade_variants):
        cmp_ = c["compare"]
        with Stage("compare", times):
            for tier in (list(c["tiers"]) if cmp_.get("per_tier") else [""]):
                if tier:
                    print(f"-- tier {tier}")
                regrade.cmd_compare(argparse.Namespace(out=str(gdir), base=cmp_["base"], cand=cmp_["cand"], tier=tier))

    (work / "timing.json").write_text(json.dumps(times, indent=1))
    print("stage seconds:", json.dumps(times))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("config")
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--out", help="response directory (existing responses are reused)")
    p.add_argument("--work", help="grading directory (pass the printed one to resume)")
    p.set_defaults(f=run)
    a = ap.parse_args()
    try:
        a.f(a)
    except ValueError as e:
        sys.exit(f"error: {e}")
