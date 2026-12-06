# Defines `testbench`, which each core's `test` script calls once per
# testbench, with util.run_cocotb's arguments:
#
#     testbench <toplevel> <python.test.module> [-g<generic>=<value>...] <sources...>
#
# On its own it runs the testbench there and then. With TESTBENCH_JOBS set to
# a file, it appends the command to that file instead, for `verify` to run
# every core's testbenches in parallel (util.run_testbenches). A
# COCOTB_TEST_FILTER set for one call (`COCOTB_TEST_FILTER=... testbench ...`)
# goes with it.

testbench() {
    if [ -n "$TESTBENCH_JOBS" ]; then
        {
            if [ -n "$COCOTB_TEST_FILTER" ]; then
                printf 'COCOTB_TEST_FILTER=%q ' "$COCOTB_TEST_FILTER"
            fi
            printf '%q ' python -m util.run_cocotb "$@"
            echo
        } >> "$TESTBENCH_JOBS"
    else
        python -m util.run_cocotb "$@"
    fi
}
