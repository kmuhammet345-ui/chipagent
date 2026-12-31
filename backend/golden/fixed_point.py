"""Pure-integer fixed-point / two's-complement helpers (STRICTLY ZERO FLOATS).

Every operation uses arbitrary-precision Python integers with explicit bit masks
so results match synthesizable Verilog arithmetic bit-for-bit.
"""

from __future__ import annotations

import math


def mask_bits(value: int, width: int) -> int:
    """Return the lowest ``width`` bits as an unsigned integer."""
    if width <= 0:
        raise ValueError(f"width must be > 0, got {width}")
    return int(value) & ((1 << width) - 1)


def to_signed(value: int, width: int) -> int:
    """Interpret the lowest ``width`` bits of ``value`` as a two's-complement signed int."""
    masked = mask_bits(value, width)
    sign_bit = 1 << (width - 1)
    if masked & sign_bit:
        return masked - (1 << width)
    return masked


def to_unsigned(value: int, width: int) -> int:
    """Alias for ``mask_bits`` representing raw hardware wire encoding."""
    return mask_bits(value, width)


def signed_bounds(width: int) -> tuple[int, int]:
    """Return ``(min_val, max_val)`` for two's-complement ``width``-bit signed integer."""
    return -(1 << (width - 1)), (1 << (width - 1)) - 1


def unsigned_bounds(width: int) -> tuple[int, int]:
    """Return ``(0, max_val)`` for ``width``-bit unsigned integer."""
    return 0, (1 << width) - 1


def saturate_signed(value: int, width: int) -> int:
    """Clamp integer ``value`` to signed ``width``-bit range."""
    lo, hi = signed_bounds(width)
    v = int(value)
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


def saturate_unsigned(value: int, width: int) -> int:
    """Clamp integer ``value`` to unsigned ``width``-bit range."""
    lo, hi = unsigned_bounds(width)
    v = int(value)
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


def arith_rshift(value: int, shift: int) -> int:
    """Exact arithmetic right shift matching Verilog ``>>>`` on signed integers.

    Python's ``>>`` on arbitrary-precision signed integers performs exact floor
    division by ``2**shift`` (sign-extending MSB), identical to Verilog ``>>>``.
    """
    if shift < 0:
        raise ValueError(f"shift must be >= 0, got {shift}")
    return int(value) >> shift


def compute_acc_width(data_w: int, coeff_w: int, num_taps: int) -> int:
    """Minimum overflow-free accumulator bit width for an N-tap FIR filter.

    ACC_W = DATA_W + COEFF_W + ceil(log2(max(2, NUM_TAPS)))
    """
    if data_w < 1 or coeff_w < 1 or num_taps < 1:
        raise ValueError("data_w, coeff_w, and num_taps must be >= 1.")
    guard_bits = int(math.ceil(math.log2(max(2, num_taps))))
    return data_w + coeff_w + guard_bits


def format_hex(value: int, width: int) -> str:
    """Format an integer (signed or unsigned) as zero-padded two's-complement hex."""
    hex_digits = (width + 3) // 4
    return f"{mask_bits(value, width):0{hex_digits}x}"
