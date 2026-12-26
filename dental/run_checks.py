"""Run receptionist checks from the terminal (same code as the Checks view).

  py dental/run_checks.py --failed --dry-run      # what would run, and how many Groq requests
  py dental/run_checks.py --failed                # rerun only the checks that failed last time
  py dental/run_checks.py --only emergency-handoff --practice kettleby
  py dental/run_checks.py --all                   # default set on every practice (~half a day's quota)
  py dental/run_checks.py --restore-first-run      # saved results back to the first live run (no Groq)
"""
import argparse
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8")

try:  # OS certificate store (local antivirus/proxy TLS roots); verification stays ON
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

from dental import practices, scenarios  # noqa: E402

FIRST_RUN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "first_live_run.json")


def plan(args, items, all_p):
    chosen_p = [all_p[i] for i in args.practice] if args.practice else list(all_p.values())
    if args.failed:
        return [(s, p) for s, p in scenarios.failed_pairs(items, all_p) if p in chosen_p]
    if args.only:
        wanted = [s for s in items if s["id"] in args.only]
        missing = set(args.only) - {s["id"] for s in wanted}
        if missing:
            sys.exit(f"Unknown scenario id(s): {', '.join(sorted(missing))}")
        return scenarios.pairs(wanted, chosen_p)
    return scenarios.pairs(scenarios.default_set(items), chosen_p)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--all", action="store_true", help="default set (not optional) on the chosen practices")
    g.add_argument("--failed", action="store_true", help="only the checks whose last result was a fail")
    g.add_argument("--only", nargs="+", metavar="ID", help="these scenario ids")
    g.add_argument("--restore-first-run", action="store_true",
                   help="replace the saved results with the first live run (4 of 10 failed); no Groq calls")
    ap.add_argument("--practice", nargs="+", metavar="ID", help="practice ids (default: all)")
    ap.add_argument("--dry-run", action="store_true", help="show the plan and estimate; no Groq calls")
    args = ap.parse_args(argv)

    if args.restore_first_run:
        os.makedirs(os.path.dirname(scenarios.LAST_PATH), exist_ok=True)
        shutil.copyfile(FIRST_RUN, scenarios.LAST_PATH)
        rows = scenarios.load_last()
        print(f"Saved results restored to the first live run: {sum(r['passed'] for r in rows)} of {len(rows)} passed.")
        return 0
    all_p, items = practices.load_all(), scenarios.load()
    if args.practice and set(args.practice) - set(all_p):
        sys.exit(f"Unknown practice id(s); choose from: {', '.join(all_p)}")
    todo = plan(args, items, all_p)
    lines, typical, high = scenarios.estimate(todo)
    print(f"{len(todo)} check(s), {lines} caller line(s) that need the model, "
          f"about {typical} Groq requests (up to {high}):")
    for s, p in todo:
        print(f"  - {p.name} · {s.get('name') or s['id']}")
    if args.dry_run or not todo:
        return 0
    try:
        rows = scenarios.run_pairs(todo, on_result=lambda r, d, t: print(
            f"[{d}/{t}] {'PASS' if r['passed'] else 'FAIL'} {r['practice']} · {r['scenario']} "
            f"({r['requests']} req) — {r['reason']}", flush=True))
    except scenarios.QuotaStop as stop:
        print(f"\nSTOPPED: {stop}. {len(stop.rows)} of {len(todo)} check(s) finished (shown above); "
              "not retrying. The rest can run tomorrow with --failed.")
        return 2
    print(f"\n{sum(r['passed'] for r in rows)}/{len(rows)} passed · {sum(r['requests'] for r in rows)} Groq requests")
    return 0 if all(r["passed"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
