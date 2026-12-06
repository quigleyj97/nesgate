# Shared setup for the top-level scripts (`verify`, `synth` and `formal`).
# Source it from the repository root; it sets:
#
# - BASE_DIR and BUILD_DIR, the repository and its build/ directory
# - GHDL (exported, for the cores' scripts), YOSYS, NEXTPNR and ECPPACK: a
#   natively installed tool (e.g. from OSS CAD Suite) if one is on the PATH,
#   otherwise a command that runs it in an amd64 hdlc/* container
# - CORES, every core's directory
#
# and defines analyze_cores, which imports every core into the build library.

BASE_DIR=$(realpath .)
BUILD_DIR=$BASE_DIR/build

CONTAINER_RUNNER=docker
TRELLIS_CONTAINER_NAME=hdlc/prjtrellis
TRELLIS_NEXTPNR_CONTAINER_NAME=hdlc/nextpnr:ecp5
GHDL_YOSYS_CONTAINER_NAME=hdlc/ghdl:yosys
# The hdlc images are amd64-only; this lets them run under emulation on arm64
CONTAINER_ARGS="--rm --platform linux/amd64 -v $BASE_DIR:/src -w /src/build"

# Usage: find_tool <binary> <container image>
find_tool() {
    if command -v "$1" > /dev/null; then
        echo "$1"
    else
        echo "$CONTAINER_RUNNER run $CONTAINER_ARGS $2 $1"
    fi
}

export GHDL=$(find_tool ghdl $GHDL_YOSYS_CONTAINER_NAME)
YOSYS=$(find_tool yosys $GHDL_YOSYS_CONTAINER_NAME)
NEXTPNR=$(find_tool nextpnr-ecp5 $TRELLIS_NEXTPNR_CONTAINER_NAME)
ECPPACK=$(find_tool ecppack $TRELLIS_CONTAINER_NAME)

CORES=()
for core in cores/*; do
    # Skip the index.md file as that's not actually a core
    if [ -d $core ]; then
        CORES+=($core)
    fi
done

# Import every core into the build library. Import them all before using any,
# since cores can depend on one another (e.g. blinky uses clock_divider).
analyze_cores() {
    mkdir -p $BUILD_DIR
    for core in "${CORES[@]}"; do
        pushd $core
        ./analyze $BUILD_DIR
        popd
    done
}
