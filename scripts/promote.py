"""Make the candidate the live model, or go back to an earlier one.

    python scripts/promote.py                  compare, ask, and make the candidate live
    python scripts/promote.py --back-to v1     go back to an earlier bundle

Then restart the API (with Docker: docker compose restart api) and commit configs/live_model.txt.
"""
import argparse
import json

from loan_default.errors import NotAllowedError
from loan_default.settings import live_version
from loan_default.stages import ROOT
from loan_default.stages.evaluate import print_comparison
from loan_default.training.promote import make_live, promote

WORK = ROOT / "pipeline"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--back-to", metavar="VERSION")
    version = parser.parse_args().back_to
    print(f"Live now: {live_version()}")
    try:
        if version:
            make_live(version)
        else:
            version = _promote_candidate()
    except NotAllowedError as error:
        raise SystemExit(f"Nothing was changed. {error}") from None
    print(f"Live from the next start of the API: {version}")


def _promote_candidate() -> str:
    path = WORK / "report.json"
    if not path.exists():
        raise NotAllowedError("There is no candidate. Run: dvc repro")
    report = json.loads(path.read_text(encoding="utf-8"))
    print_comparison(report)
    if report["better"] and input('\nType "go live" to approve it: ').strip() != "go live":
        raise NotAllowedError("It was not approved")
    return promote(WORK / "candidate", report)


if __name__ == "__main__":
    main()
