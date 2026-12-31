"""Vector-by-vector bit-exact comparator between NumPy golden model and RTL output."""

from __future__ import annotations

from backend.schemas import MismatchDetail

from .fixed_point import format_hex


def compare_vectors(
    stimulus: list[int],
    expected: list[int],
    actual: list[int],
    out_w: int,
    signed: bool,
    max_details: int = 10,
) -> tuple[int, int, list[MismatchDetail], str]:
    """Compare ``expected`` vs ``actual`` integer vectors sample-by-sample.

    Returns:
        ``(matched_count, total_count, first_mismatches, diagnostic_hint)``
    """
    total = len(expected)
    if len(actual) != total:
        return (
            0,
            total,
            [],
            f"LENGTH_MISMATCH: expected {total} samples, got {len(actual)} from RTL.",
        )

    matched = 0
    mismatches: list[MismatchDetail] = []
    neg_input_mismatches = 0
    pos_only_mismatches = 0

    for idx, (inp, exp, act) in enumerate(zip(stimulus, expected, actual)):
        if exp == act:
            matched += 1
        else:
            if len(mismatches) < max_details:
                mismatches.append(
                    MismatchDetail(
                        vector_index=idx,
                        input_sample=int(inp),
                        expected=int(exp),
                        actual=int(act),
                        expected_hex=format_hex(exp, out_w),
                        actual_hex=format_hex(act, out_w),
                    )
                )
            if inp < 0 or exp < 0:
                neg_input_mismatches += 1
            else:
                pos_only_mismatches += 1

    if matched == total:
        return matched, total, [], "EXACT_MATCH: 100% bit-exact equivalence verified."

    # Check 1-cycle latency shift pattern
    if total >= 4:
        shift_pos = sum(1 for i in range(total - 1) if expected[i] == actual[i + 1])
        shift_neg = sum(1 for i in range(1, total) if expected[i] == actual[i - 1])
        if shift_pos >= int(total * 0.9) or shift_neg >= int(total * 0.9):
            return (
                matched,
                total,
                mismatches,
                "OFF_BY_ONE_LATENCY: RTL output stream appears shifted by 1 clock cycle (check out_valid pipeline).",
            )

    if signed and neg_input_mismatches > 0 and pos_only_mismatches == 0:
        return (
            matched,
            total,
            mismatches,
            "SIGN_MISMATCH: Positive samples match while negative samples fail (check `signed` declarations / sign extension).",
        )

    return (
        matched,
        total,
        mismatches,
        f"VALUE_MISMATCH: {total - matched}/{total} vectors differ (check accumulator width, coefficients, or rounding/saturation).",
    )
