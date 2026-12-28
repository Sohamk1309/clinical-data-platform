"""Mini Clinical Data Platform. One command runs everything:

    python run.py --data-dir path/to/coherent-clinical-data-csv --serve
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from clinical.config import DATABASE_NAME, DEFAULT_OUTPUT_DIR


def main() -> int:
    parser = argparse.ArgumentParser(description="Turn raw patient CSV files into a private dataset that answers count questions.")
    parser.add_argument("--data-dir", type=Path, help="folder with patients, conditions, medications and observations CSV files")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="where results go (default: output)")
    parser.add_argument("--no-date-shift", action="store_true", help="keep the original dates, to compare answers")
    parser.add_argument("--bad-inputs", action="store_true", help="run the bad input tests and exit")
    parser.add_argument("--serve", action="store_true", help="open the web page and query API afterwards")
    parser.add_argument("--no-overlap-check", action="store_true",
                        help="answer questions even if they are very close to earlier ones (supervised use only)")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not (args.data_dir or args.bad_inputs or args.serve):
        parser.error("give --data-dir, --bad-inputs or --serve")

    if args.bad_inputs:
        return _run_bad_inputs()
    if args.data_dir and not _run_pipeline(args):
        return 1
    if args.serve:
        return _serve(args)
    return 0


def _run_pipeline(args) -> bool:
    from clinical.ingest import InputError
    from clinical.leak_scan import PrivacyLeak
    from clinical.pipeline import run
    try:
        report = run(args.data_dir.expanduser(), args.output_dir, shift_dates=not args.no_date_shift)
    except (InputError, PrivacyLeak, RuntimeError, ValueError) as error:
        print(f"\nStopped: {error}", file=sys.stderr)
        return False
    print(f"\n{'File':<14}{'Rows read':>12}{'Kept':>12}{'Removed':>10}")
    for row in report["files"]:
        print(f"{row['file']:<14}{row['read']:>12,}{row['kept']:>12,}{row['removed']:>10,}")
    for row in report["rejections"]:
        print(f"  removed {row['rows']:,} from {row['file']}: {row['rule']}")
    scan = report["leak_scan"]
    print(f"\nLeak scan passed: {scan['identifiers_searched']:,} original identifiers, none found in the outputs")
    question = report["research_question"]
    print(f"\n{question['text']}\nAnswer: {question['count'] if question['status'] == 'ok' else question['message']}")
    print(f"\nFinished in {report['seconds']} seconds. Results are in {args.output_dir}")
    return True


def _run_bad_inputs() -> int:
    from clinical.bad_inputs import run_bad_input_tests
    results = run_bad_input_tests()
    for result in results:
        print(f"{'PASS' if result['passed'] else 'FAIL'}  {result['title']}\n      gave it: {result['input']}\n      result:  {result['actual']}")
    print(f"\n{sum(result['passed'] for result in results)} of {len(results)} handled as expected")
    return 0 if all(result["passed"] for result in results) else 1


def _serve(args) -> int:
    if not (args.output_dir / DATABASE_NAME).exists():
        print("No results yet. Run with --data-dir first.", file=sys.stderr)
        return 1
    import uvicorn
    from clinical.api import create_app
    print(f"\nOpen http://127.0.0.1:{args.port}  (press Ctrl+C to stop)")
    uvicorn.run(create_app(args.output_dir, overlap_check=not args.no_overlap_check), host="127.0.0.1", port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
