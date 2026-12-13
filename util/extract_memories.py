"""Move the memory contents in GHDL's Verilog output into `$readmemh` files.

`ghdl --synth --out=verilog` initializes a memory with one assignment per
word, in an `initial` block. Yosys's Verilog frontend takes time that grows
with the square of their number: minutes for the frame buffer's 64 Ki words,
and much longer for an MMC1 cartridge's ROMs. It reads the same contents from
a `$readmemh` file in no time.

Each memory's contents go to `<netlist>.<n>.hex`, next to the netlist, which
then has to be read from that directory. Small memories are left alone.

Usage: python -m util.extract_memories <netlist.v>
"""

import re
import sys
from pathlib import Path

#: Leave memories with fewer words than this in the netlist
MIN_WORDS = 1024

WORD = re.compile(r"\s*(\w+)\[(\d+)\] = (\d+)'b([01]+);\s*")


def extract(netlist: Path) -> int:
    """Rewrite `netlist`, and return how many memories it moved out."""
    output: list[str] = []
    #: The `initial` block being read, and its words by address, for as long
    #: as it's nothing but assignments to one memory
    block: list[str] = []
    words: dict[int, str] = {}
    memory = ""
    moved = 0

    for line in netlist.read_text().splitlines(keepends=True):
        if not block:
            if line.strip() == "initial begin":
                block, words, memory = [line], {}, ""
            else:
                output.append(line)
            continue
        block.append(line)
        match = WORD.fullmatch(line)
        if match and memory in ("", match[1]):
            memory = match[1]
            digits = (int(match[3]) + 3) // 4
            words[int(match[2])] = f"{int(match[4], 2):0{digits}x}"
            continue
        if line.strip() == "end" and len(words) >= MIN_WORDS and sorted(words) == list(range(len(words))):
            contents = netlist.with_name(f"{netlist.name}.{moved}.hex")
            contents.write_text("".join(f"{words[address]}\n" for address in range(len(words))))
            block = [f'  initial $readmemh("{contents.name}", {memory});\n']
            moved += 1
        output += block
        block = []

    output += block
    netlist.write_text("".join(output))
    return moved


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python -m util.extract_memories <netlist.v>", file=sys.stderr)
        sys.exit(1)
    print(f"Moved {extract(Path(sys.argv[1]))} memories out of {sys.argv[1]}")
