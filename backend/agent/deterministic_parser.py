"""Deterministic TR/EN hardware specification parser (zero API key required).

This module is the mandatory default backbone of ChipAgent. It parses both:
  1. FIR design/verification commands (e.g. "16-bit 8-tap signed FIR, katsayılar 1 2 3 4 4 3 2 1")
  2. Synthesis commands (e.g. "24-bit 16-tap FIR sentezle, yosys alan raporu")
  3. Bug-injection & auto-repair commands (e.g. "inject acc_truncation bug and repair it")

And emits hardware-aware engineering warnings (auto-computed ACC_W, negative
coefficients vs unsigned mode, tap count vs coefficient count mismatch, etc.).
"""

from __future__ import annotations

import math
import re

from backend.golden.fixed_point import compute_acc_width
from backend.schemas import BugChoice, FIRSpec, IntentType, ParsedDesignCommand

_BUG_KEYWORDS: dict[str, BugChoice] = {
    "missing_signed": "missing_signed",
    "unsigned_bug": "missing_signed",
    "signed_bug": "missing_signed",
    "eksik signed": "missing_signed",
    "isaret hatasi": "missing_signed",
    "işaret hatası": "missing_signed",
    "acc_truncation": "acc_truncation",
    "truncation": "acc_truncation",
    "kırpma": "acc_truncation",
    "kirpma": "acc_truncation",
    "akümülatör": "acc_truncation",
    "akumulator": "acc_truncation",
    "out_valid_latency": "out_valid_latency",
    "latency": "out_valid_latency",
    "gecikme": "out_valid_latency",
    "random": "random",
    "rastgele": "random",
}


def _extract_coeffs(text: str) -> list[int] | None:
    """Extract explicit integer coefficient list from Turkish/English phrasing."""
    # Pattern 1: bracketed list like coeffs=[-2, 5, 5, -2] or katsayılar: [1, 2, 3, 4]
    m_br = re.search(
        r"(?:katsay[ıi]lar|coeffs?|taps?)\s*(?:=|:)?\s*\[([^\]]+)\]",
        text,
        flags=re.IGNORECASE,
    )
    if m_br:
        nums = [int(n) for n in re.findall(r"[+-]?\d+", m_br.group(1))]
        if len(nums) >= 2:
            return nums

    # Pattern 2: space/comma separated integers after "katsayılar" / "coeffs"
    m_sp = re.search(
        r"(?:katsay[ıi]lar|coeffs?)\s*(?:=|:)?\s*([+-]?\d+(?:[\s,]+\s*[+-]?\d+)+)",
        text,
        flags=re.IGNORECASE,
    )
    if m_sp:
        nums = [int(n) for n in re.findall(r"[+-]?\d+", m_sp.group(1))]
        if len(nums) >= 2:
            return nums

    return None


def _default_symmetric_coeffs(num_taps: int) -> list[int]:
    """Generate simple positive symmetric integer taps for unspecified coefficients."""
    half = (num_taps + 1) // 2
    left = [min(i + 1, 6) for i in range(half)]
    if num_taps % 2 == 0:
        return left + list(reversed(left))
    return left + list(reversed(left[:-1]))


def parse_command_deterministic(text: str) -> tuple[ParsedDesignCommand, bool, list[str]]:
    """Parse semi-structured TR/EN hardware design, synthesis, or repair prompt."""
    cleaned = text.strip()
    low = cleaned.lower()
    warnings: list[str] = []

    # 1) Detect bug choice & intent
    bug_type: BugChoice | None = None
    for kw, choice in _BUG_KEYWORDS.items():
        if kw in low:
            bug_type = choice
            break

    is_repair_intent = bug_type is not None or bool(
        re.search(r"\b(inject|bug|repair|fix|onar|d[uü]zelt|tamir|bozuk)\b", low)
    )
    is_synth_intent = not is_repair_intent and bool(
        re.search(r"\b(synth|synthesize|yosys|sentez|alan|area|h[uü]cre|gate)\b", low)
    )
    intent: IntentType = "repair" if is_repair_intent else ("synthesize" if is_synth_intent else "verify")
    if intent == "repair" and bug_type is None:
        bug_type = "random"
        warnings.append("No specific bug type named for repair; defaulted to 'random'.")

    # 2) Extract bit width
    m_dw = re.search(r"(?:data_?w\s*(?:=|:)?\s*)?(\d+)\s*[-\s]?bit\b", low)
    if m_dw:
        data_w = max(4, min(32, int(m_dw.group(1))))
    else:
        m_n = re.search(r"\bN\s*=\s*(\d+)\b", cleaned)
        data_w = max(4, min(32, int(m_n.group(1)))) if m_n else 16

    # 3) Extract tap count & coefficients
    m_taps = re.search(r"(\d+)\s*[-\s]?taps?\b", low)
    requested_taps = int(m_taps.group(1)) if m_taps else None
    coeffs = _extract_coeffs(cleaned)

    if coeffs is None:
        num_taps = requested_taps if (requested_taps and requested_taps >= 2) else 8
        coeffs = _default_symmetric_coeffs(num_taps)
        if intent != "repair":
            warnings.append(
                f"Coefficients not specified; using default symmetric {num_taps}-tap integer taps: {coeffs}."
            )
    elif requested_taps is not None and len(coeffs) != requested_taps:
        warnings.append(
            f"Requested {requested_taps}-tap but provided {len(coeffs)} coefficients; using actual coefficient count ({len(coeffs)})."
        )

    # 4) Signed vs unsigned + hardware safety check for negative coefficients
    if re.search(r"\b(unsigned|i[sş]aretsiz)\b", low):
        signed = False
    elif re.search(r"\b(signed|i[sş]aretli)\b", low):
        signed = True
    else:
        signed = True

    if any(c < 0 for c in coeffs) and not signed:
        warnings.append(
            "Negative coefficients detected while 'unsigned' was requested; forced signed=True for valid two's-complement hardware."
        )
        signed = True

    # 5) Output shift (auto-inferred from sum of abs(coeffs) if omitted)
    m_shift = re.search(r"(?:out_?shift|shift|kayd[ıi]rma)\s*(?:=|:)?\s*(\d+)\b", low)
    if m_shift:
        out_shift = max(0, min(32, int(m_shift.group(1))))
    else:
        coeff_sum = max(1, sum(abs(c) for c in coeffs))
        out_shift = int(math.floor(math.log2(coeff_sum)))
        warnings.append(
            f"out_shift not specified; auto-inferred out_shift={out_shift} from coeff sum={coeff_sum}."
        )

    # 6) Saturate vs wrap
    saturate = not bool(re.search(r"\b(wrap|truncate|sarma)\b", low))

    # 7) Vector count
    m_vec = re.search(r"(\d+)\s*(?:vectors?|vekt[oö]r|[oö]rnek|samples?)\b", low)
    num_vectors = max(16, min(4096, int(m_vec.group(1)))) if m_vec else 256

    # 8) Always emit informative ACC_W warning when not explicitly provided
    acc_w = compute_acc_width(data_w, data_w, len(coeffs))
    if not re.search(r"\bacc_?w\b", low):
        warnings.append(
            f"ACC_W not specified; auto-sized to overflow-free {acc_w} bits "
            f"(DATA_W={data_w} + COEFF_W={data_w} + ceil(log2(max(2, {len(coeffs)}))))."
        )

    # Completeness heuristic: deterministic is complete when user gave a clear keyword/spec
    has_domain_anchor = bool(
        re.search(r"\b(fir|tap|bit|katsay|coeff|inject|bug|repair|onar|yosys|synth|sentez|acc_truncation|missing_signed|out_valid_latency)\b", low)
    )
    spec = FIRSpec(
        name=f"fir_{data_w}b_{len(coeffs)}t",
        data_w=data_w,
        coeff_w=data_w,
        out_w=data_w,
        coeffs=coeffs,
        out_shift=out_shift,
        signed=signed,
        saturate=saturate,
        num_vectors=num_vectors,
    )
    cmd = ParsedDesignCommand(
        intent=intent,
        spec=spec,
        bug_type=bug_type,
        parser_mode="deterministic",
        raw_input=cleaned,
    )
    return cmd, has_domain_anchor, warnings
