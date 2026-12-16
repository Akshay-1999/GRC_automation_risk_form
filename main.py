"""Entry point: run one or more automation steps.

    python main.py full           # the whole flow: form > infolet > report > view report
    python main.py                # sign in only
    python main.py login          # same
    python main.py --list         # show available steps
"""

from __future__ import annotations

import argparse
import logging
import sys

from grc.config import ConfigError, load_settings
from grc.flows import FLOWS, GROUPS
from grc.reporting import IstFormatter
from grc.runner import UnknownFlowError, run_flows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MetricStream GRC automation")
    parser.add_argument("flows", nargs="*", default=["login"], help="steps to run")
    parser.add_argument("--list", action="store_true", help="list available steps")
    args = parser.parse_args(argv)

    if args.list:
        for name, steps in GROUPS.items():
            print(f"{name}  (= {' + '.join(steps)} and their prerequisites)")
        print("\n".join(FLOWS))
        return 0

    console = logging.StreamHandler()
    console.setLevel(logging.INFO)  # tracebacks (DEBUG) go to run.log only
    console.setFormatter(IstFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[console])

    try:
        run_flows(args.flows, load_settings())
    except (ConfigError, UnknownFlowError) as exc:
        logging.error("%s", exc)
        return 1
    except Exception as exc:
        # Step failures are already logged with a full traceback in the run's run.log.
        logging.error("Run failed: %s: %s", type(exc).__name__, str(exc).splitlines()[0] if str(exc) else "")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
