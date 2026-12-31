"""Pure-Python IEEE-1364 VCD parser for real Icarus Verilog waves.vcd output."""

from __future__ import annotations

from pathlib import Path
import re

from backend.golden.fixed_point import format_hex, to_signed, to_unsigned
from backend.schemas import VCDTransition, VCDSignalTrace, VCDWaveform


def _decode_raw(raw: str, width: int, signed: bool) -> tuple[int | None, str | None]:
    low = raw.lower()
    if "x" in low or "z" in low:
        return None, low
    try:
        uval = int(low, 2)
    except ValueError:
        return None, low
    ival = to_signed(uval, width) if signed else to_unsigned(uval, width)
    return ival, format_hex(uval, width)


def parse_vcd_file(
    vcd_path: str | Path,
    target_signals: list[str] | None = None,
    signed_signals: set[str] | None = None,
    max_time: int | None = None,
) -> VCDWaveform:
    """Parse a real ``waves.vcd`` file into timestamped JSON-ready signal traces.

    Prefers DUT-scoped signals (scope containing ``dut``) when multiple scopes
    declare signals with the same name.
    """
    path = Path(vcd_path)
    if not path.is_file():
        raise FileNotFoundError(f"VCD file not found: {path}")

    wanted = list(target_signals) if target_signals is not None else [
        "clk", "rst_n", "in_valid", "in_data", "out_valid", "out_data"
    ]
    signed_set = set(signed_signals) if signed_signals is not None else {"in_data", "out_data"}

    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    timescale = "1ns"
    scope_stack: list[str] = []
    # symbol -> list of (name, scope, width)
    sym_meta: dict[str, list[tuple[str, str, int]]] = {}
    i = 0
    in_header = True

    while i < len(lines) and in_header:
        line = lines[i].strip()
        if line.startswith("$timescale"):
            # Handle single-line or multi-line $timescale
            if "$end" in line:
                ts = line.replace("$timescale", "").replace("$end", "").strip()
                if ts:
                    timescale = ts
            else:
                i += 1
                if i < len(lines):
                    timescale = lines[i].replace("$end", "").strip()
        elif line.startswith("$scope"):
            parts = line.split()
            if len(parts) >= 3:
                scope_stack.append(parts[2])
        elif line.startswith("$upscope"):
            if scope_stack:
                scope_stack.pop()
        elif line.startswith("$var"):
            # $var wire 16 ! in_data [15:0] $end
            parts = line.split()
            if len(parts) >= 5:
                width = int(parts[2])
                sym = parts[3]
                name = parts[4]
                scope_str = ".".join(scope_stack)
                sym_meta.setdefault(sym, []).append((name, scope_str, width))
        elif line.startswith("$enddefinitions"):
            in_header = False
        i += 1

    # Select best symbol per requested signal name (prefer scope containing 'dut')
    selected: dict[str, tuple[str, str, int]] = {}  # sig_name -> (sym, scope, width)
    for target in wanted:
        matches: list[tuple[str, str, int]] = []
        for sym, entries in sym_meta.items():
            for name, scope, width in entries:
                if name == target:
                    matches.append((sym, scope, width))
        if not matches:
            continue
        # Prefer DUT scope over testbench scope
        matches.sort(key=lambda item: (0 if item[1].endswith(".dut") or item[1] == "dut" else 1, len(item[1])))
        selected[target] = matches[0]

    sym_to_targets: dict[str, list[str]] = {}
    traces: dict[str, VCDSignalTrace] = {}
    for sig_name, (sym, scope, width) in selected.items():
        sym_to_targets.setdefault(sym, []).append(sig_name)
        traces[sig_name] = VCDSignalTrace(
            name=sig_name,
            scope=scope,
            width=width,
            signed=(sig_name in signed_set and width > 1),
            transitions=[],
        )

    cur_time = 0
    end_time = 0
    for raw_line in lines[i:]:
        line = raw_line.strip()
        if not line or line.startswith("$"):
            continue
        if line.startswith("#"):
            cur_time = int(line[1:])
            if max_time is not None and cur_time > max_time:
                break
            if cur_time > end_time:
                end_time = cur_time
            continue

        # Vector change: "b10101 !"
        if line[0] in ("b", "B"):
            parts = line.split()
            if len(parts) == 2:
                val_bits = parts[0][1:]
                sym = parts[1]
                if sym in sym_to_targets:
                    for sig_name in sym_to_targets[sym]:
                        tr = traces[sig_name]
                        padded = val_bits.zfill(tr.width) if all(c in "01" for c in val_bits) else val_bits
                        ival, hval = _decode_raw(padded, tr.width, tr.signed)
                        if not tr.transitions or tr.transitions[-1].time != cur_time:
                            tr.transitions.append(
                                VCDTransition(time=cur_time, raw=padded, int_val=ival, hex_val=hval)
                            )
                        else:
                            tr.transitions[-1] = VCDTransition(
                                time=cur_time, raw=padded, int_val=ival, hex_val=hval
                            )
        # Scalar change: "0!", "1!", "x!", "z!"
        elif len(line) >= 2 and line[0] in ("0", "1", "x", "X", "z", "Z"):
            val = line[0].lower()
            sym = line[1:]
            if sym in sym_to_targets:
                for sig_name in sym_to_targets[sym]:
                    tr = traces[sig_name]
                    ival, hval = _decode_raw(val, tr.width, False)
                    if not tr.transitions or tr.transitions[-1].time != cur_time:
                        tr.transitions.append(
                            VCDTransition(time=cur_time, raw=val, int_val=ival, hex_val=hval)
                        )
                    else:
                        tr.transitions[-1] = VCDTransition(
                            time=cur_time, raw=val, int_val=ival, hex_val=hval
                        )

    return VCDWaveform(timescale=timescale, end_time=end_time, signals=traces)
