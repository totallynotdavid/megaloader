"""Check that the built-in Gofile salt matches the one gofile.io serves.

Gofile rotates the salt in its website-token script every few months, and a
stale salt makes every Gofile extraction fail with a 401. This reads the live
salt by running the script (gofile_salt.js, under bun) and exits 1 with the new
value when it differs from BUILTIN_SALT in the Gofile plugin.
"""

import argparse
import shutil
import subprocess
import sys

from pathlib import Path

import requests

from megaloader.fetcher import DEFAULT_HEADERS
from megaloader.plugins.gofile import BUILTIN_SALT


SCRIPT_URL = "https://gofile.io/js/wt.obf.js"
RUNNER = Path(__file__).resolve().with_name("gofile_salt.js")
TIMEOUT = 30


def fetch_script() -> str:
    response = requests.get(SCRIPT_URL, headers=DEFAULT_HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    return response.text


def live_salt(script: str) -> str:
    bun = shutil.which("bun")
    if bun is None:
        msg = "bun is not on PATH; run this through `mise run gofile:salt`"
        raise RuntimeError(msg)
    result = subprocess.run(
        [bun, str(RUNNER)],
        input=script,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        check=False,
    )
    if result.returncode != 0:
        msg = f"could not read the salt from the script: {result.stderr.strip()}"
        raise RuntimeError(msg)
    return result.stdout.strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--script",
        type=Path,
        help=f"read a saved copy of the script instead of {SCRIPT_URL}",
    )
    args = parser.parse_args(argv)

    script = args.script.read_text() if args.script else fetch_script()
    salt = live_salt(script)
    if salt == BUILTIN_SALT:
        print(f"Gofile salt unchanged: {salt}")
        return 0
    print(
        f"Gofile salt rotated: the plugin has {BUILTIN_SALT}, gofile.io serves "
        f"{salt}. Set BUILTIN_SALT in packages/core/megaloader/plugins/gofile.py "
        "and release core."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
