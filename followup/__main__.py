"""Task 2 command line: one command turns a call transcript into an email + one-pager.

Run from the project root (venv active, vendor API running for new companies):
    python -m followup --transcript data/call_transcript.md --company brandtwerk-software.de
    python -m followup --transcript tests/fixtures/call_de.md --company feincore.at        # German
    python -m followup --transcript call.vtt --company x.de --call-date 2026-03-10 --ae "Lena Vogt"
    python -m followup … --approve                     # approve if nothing blocks
    python -m followup … --approve --override "Markers kept on purpose: answers come Friday"
    python -m followup … --regenerate 1                # a fresh draft from the writer

It prints what the AE needs: where the files are, every check, what blocks Approve, and the
cost. A rerun with the same inputs makes 0 Claude and 0 vendor calls (all cached).
Exit code: 0 = draft (or approved), 2 = the AE must fill in fields, 1 = the transcript can't be used.

The AE's screen (followup/app.py) runs the same pipeline.run().

LIVE CHANGES:
    A new command-line option (e.g. another form field) → parse_args() + ae_input().
"""
import argparse
import datetime as dt
import logging
import sys
from pathlib import Path

from common import api_client
from common import llm as L
from common.config import PROJECT_ROOT, load_config, load_playbook
from common.log import setup_logging
from followup import pipeline

log = logging.getLogger("followup")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """The command-line options. Example: parse_args(["--transcript", "t.md", "--company", "x.de"])."""
    parser = argparse.ArgumentParser(prog="python -m followup", description="Call transcript → follow-up email + one-pager.")
    parser.add_argument("--transcript", required=True, type=Path, help="the call transcript (any format)")
    parser.add_argument("--company", help="the company's website, e.g. brandtwerk-software.de")
    parser.add_argument("--today", type=dt.date.fromisoformat, help="the day the follow-up is written (default: day after the call)")
    # The AE form, for transcripts that don't say these (CLAUDE.md "Required → AE form").
    parser.add_argument("--call-date", help="YYYY-MM-DD, if the transcript has no date")
    parser.add_argument("--ae", help="the AE's name as in config.yaml followup.ae_directory")
    parser.add_argument("--language", choices=["en", "de"])
    parser.add_argument("--framework", choices=["ISO 27001", "TISAX AL2", "SOC 2"])
    parser.add_argument("--speakers-confirmed", action="store_true", help="Claude's guess of who is who is right")
    parser.add_argument("--regenerate", type=int, default=0, metavar="N", help="ask the writer for draft N (1, 2, …)")
    parser.add_argument("--approve", action="store_true", help="approve the draft if nothing blocks it")
    parser.add_argument("--override", help="approve anyway, with this note (red checks or open markers)")
    return parser.parse_args(argv)


def ae_input(args: argparse.Namespace) -> dict | None:
    """The form values given on the command line, as fields.resolve() expects them.

    Example: ae_input(parse_args([… "--call-date", "2026-03-10"])) -> {"call_date": "2026-03-10"}
    """
    values = {"call_date": args.call_date, "ae": args.ae, "language": args.language,
              "framework": args.framework, "speakers_confirmed": args.speakers_confirmed or None}
    values = {k: v for k, v in values.items() if v}
    return values or None


def report(state: dict) -> None:
    """Print the result for the AE: files, checks, what blocks Approve, warnings."""
    print(f"\n== {state['stage'].upper()} ==")
    if state["message"]:
        print(state["message"])
    if state["stage"] == "form":
        for name, row in state["resolved"]["fields"].items():
            if row["status"] == "form":
                print(f"  - {name.replace('_', ' ')}: {row['note']}")
        print("Fill them in on the command line: --call-date, --ae, --language, --framework, --speakers-confirmed")
    if state["rendered"]:
        print("\nFiles:")
        for name, path in state["rendered"]["files"].items():
            if path:
                print(f"  {name:5} {path.relative_to(PROJECT_ROOT) if path.is_relative_to(PROJECT_ROOT) else path}")
    if state["checks"]:
        print("\nChecks:")
        for c in state["checks"]:
            mark = "OK " if c["ok"] else ("ERR" if c["level"] == "error" else "WARN")
            print(f"  {mark:4} {c['name']}: {c['detail']}")
    if state["blocking"] and state["stage"] != "approved":
        print("\nApprove is blocked by:")
        for reason in state["blocking"]:
            print(f"  - {reason}")
    if state["warnings"]:
        print("\nFor the AE:")
        for warning in state["warnings"]:
            print(f"  - {warning}")


def main(argv: list[str] | None = None) -> int:
    """Run the pipeline once from the command line. Returns the exit code."""
    args = parse_args(argv)
    cfg, playbook = load_config(), load_playbook()
    log_file = setup_logging(PROJECT_ROOT / "output" / "followup_logs")
    client = api_client.make_client(cfg)
    llm = L.make_llm(cfg, client["conn"], "followup_llm")

    state = pipeline.run(args.transcript.read_text(), args.company, cfg, playbook, client, llm,
                         ae_input=ae_input(args), today=args.today, attempt=args.regenerate)
    if state["stage"] == "draft" and (args.approve or args.override):
        state = pipeline.approve(state, args.override)

    report(state)
    api_client.log_summary(client)            # vendor calls per stage, cache hits
    L.log_summary(llm)                        # Claude requests, cache hits, cost
    print(f"\nClaude cost this run: ${llm['cost']:.3f} · log: {log_file.relative_to(PROJECT_ROOT)}")
    return {"problem": 1, "form": 2}.get(state["stage"], 0)


if __name__ == "__main__":
    sys.exit(main())
