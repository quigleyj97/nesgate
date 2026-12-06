"""Run testbench commands in parallel, as `verify` collects them from every
core's `test` script (see util/testbench.sh).

Usage: python -m util.run_testbenches <job file>

Each line of the job file is a shell command that runs one testbench (a
`python -m util.run_cocotb ...` line). Every testbench builds into its own
build/<toplevel>[-<generics>]/ directory, so they can run side by side. Each
one's output is printed whole once it finishes, so outputs don't interleave
(folded into a group on GitHub Actions). Every testbench runs, even after one
fails, and the failures are listed at the end.

TEST_JOBS sets how many run at once (default: one per CPU).
"""

import os
import shlex
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

root_path = Path(__file__).resolve().parent.parent
on_github = os.getenv("GITHUB_ACTIONS") == "true"


def source_count(command: str) -> int:
    return sum(1 for arg in shlex.split(command) if arg.endswith(".vhdl"))


def run(command: str) -> tuple[int, str, float]:
    start = time.monotonic()
    result = subprocess.run(
        ["bash", "-c", command],
        cwd=root_path,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return result.returncode, result.stdout, time.monotonic() - start


def main(job_file: str) -> int:
    commands = [line for line in Path(job_file).read_text().splitlines() if line.strip()]
    # Start the testbenches with the most sources first. They're the whole
    # chips, which take longest, so they shouldn't be left until last.
    commands.sort(key=source_count, reverse=True)
    workers = int(os.getenv("TEST_JOBS") or os.cpu_count() or 1)
    print(f"Running {len(commands)} testbenches, {workers} at a time", flush=True)

    failed = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(run, command): command for command in commands}
        for future in as_completed(futures):
            command = futures[future]
            returncode, output, duration = future.result()
            status = "passed" if returncode == 0 else "FAILED"
            title = f"[{status} in {duration:.0f} s] {command}"
            if on_github:
                print(f"::group::{title}\n{output.rstrip()}\n::endgroup::", flush=True)
            else:
                print(f"=== {title}\n{output}", flush=True)
            if returncode != 0:
                failed.append(command)

    if failed:
        print(f"{len(failed)} of {len(commands)} testbenches failed:", file=sys.stderr)
        for command in failed:
            print(f"  {command}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
