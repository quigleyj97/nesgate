import os
import sys
from importlib.util import find_spec
from pathlib import Path

from cocotb_tools.check_results import get_results
from cocotb_tools.runner import get_runner

from util.copra_stubs import restore_casing

sim = os.getenv("SIM", "ghdl")
root_path = Path(__file__).resolve().parent.parent
stub_dir = root_path / "typings"
# Write DUT type stubs (for Pylance and Pyright) whenever Copra, a dev
# dependency, is installed. Set COPRA=0 to opt out.
write_stubs = find_spec("copra") is not None and os.getenv("COPRA") != "0"

def run_cocotb_test(
    toplevel_name: str,
    test_name: str,
    sources: list[str],
    generics: dict[str, str] | None = None,
):
    """Build and test toplevel_name. Each of generics overrides a generic of
    the toplevel, and a variant with generics builds into its own directory,
    build/<toplevel>-<generic>_<value>[-...]. The testbench can read each one
    from the GENERIC_<name> environment variable."""
    generics = generics or {}
    build_name = "-".join([toplevel_name, *(f"{name}_{value}" for name, value in generics.items())])
    build_dir = root_path / "build" / build_name
    runner = get_runner(sim)
    runner.build(
        sources=sources,
        hdl_toplevel=toplevel_name,
        build_dir=build_dir,
        parameters=generics,
    )

    # Copra's autostub module runs first and writes the stub into the build
    # directory. It's moved into typings/ after, in one step, since `verify`
    # runs testbenches in parallel and two variants of a toplevel would
    # otherwise write typings/<toplevel>.pyi at once.
    test_modules = [test_name]
    extra_env = {f"GENERIC_{name}": value for name, value in generics.items()}
    stub = build_dir / f"{toplevel_name}.pyi"
    if write_stubs:
        test_modules.insert(0, "copra.integration.autostub")
        extra_env |= {"COPRA_STUB_DIR": str(build_dir), "COPRA_STUB_FILENAME": stub.name}
        # Copra's stub is written by a cocotb test, which a COCOTB_TEST_FILTER
        # would skip, so let it through too. cocotb searches each test's full
        # name. The runner takes this variable from os.environ over extra_env.
        test_filter = os.getenv("COCOTB_TEST_FILTER")
        if test_filter:
            os.environ["COCOTB_TEST_FILTER"] = rf"(?:{test_filter})|^copra\.integration\.autostub\.copra_autostub$"

    results_xml = runner.test(
        hdl_toplevel=toplevel_name,
        test_module=test_modules,
        plusargs=mk_plusargs(toplevel_name),
        extra_env=extra_env,
    )

    if write_stubs:
        restore_casing(stub, sources)
        stub_dir.mkdir(exist_ok=True)
        stub.replace(stub_dir / stub.name)

    # Outside pytest, runner.test() only fails if the simulator does, not if a
    # test does, so check the results here. Otherwise `test` and `verify` carry
    # on with failing tests.
    num_tests, num_failed = get_results(results_xml)
    if num_failed:
        print(f"ERROR: {num_failed} of {num_tests} tests failed in {test_name}", file=sys.stderr)
        sys.exit(1)

def mk_plusargs(test_name: str) -> list[str]:
    plusargs = []
    waveform_file = os.getenv("WAVE")
    if waveform_file is not None:
        plusargs.append("--vcd=" + f"{test_name}.vcd")
    return plusargs

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python run_cocotb.py <toplevel_name> <test_name> [-g<generic>=<value>...] <source_files...>")
        sys.exit(1)
    args = sys.argv[3:]
    generics = dict(arg[2:].split("=", 1) for arg in args if arg.startswith("-g"))
    sources = [arg for arg in args if not arg.startswith("-g")]
    run_cocotb_test(sys.argv[1], sys.argv[2], sources, generics)