"""Claim assessment and report rendering for the fixed profile."""

from __future__ import annotations

import json
from typing import Dict, List, Optional

from .claims import CLAIM_BY_ID, Claim

VERDICT_LABELS = {
    "supported": "SUPPORTED",
    "contradicted": "CONTRADICTED",
    "unsupported": "UNSUPPORTED",
    "unavailable": "SOURCE UNAVAILABLE",
    "unverified": "NOT CHECKED",
}


def assess_claim(claim: Claim, result: Dict) -> Dict[str, object]:
    """Turn one structured web_fetch result into a verdict for ``claim``.

    ``result`` is the JSON object returned by the fixed ``web_fetch`` tool
    (``ok``, ``truncated_source``, ``passages``, ``error``...). The logic is a
    transparent keyword/term check against the claim's support and
    contradiction terms, plus the source-status rules.
    """
    if not result.get("ok"):
        error = result.get("error") or {}
        kind = error.get("kind", "unknown")
        if kind == "not_found":
            reason = "Cited source returned HTTP 404 (permanent). Claim left unverified."
        else:
            reason = f"Cited source failed ({kind}). Claim left unverified."
        return {
            "claim_id": claim.id,
            "verdict": "unavailable",
            "confidence": 0.0,
            "source": None,
            "cited_url": result.get("url") or claim.cited_url,
            "reason": reason,
            "evidence": "",
        }

    passages: List[str] = result.get("passages") or []
    haystack = " ".join(passages).lower()
    source = result.get("url") or claim.cited_url

    for term in claim.contradict_terms:
        if term.lower() in haystack:
            evidence = _evidence_for(passages, term)
            return {
                "claim_id": claim.id,
                "verdict": "contradicted",
                "confidence": 0.9,
                "source": source,
                "cited_url": claim.cited_url,
                "reason": f"Evidence contradicts the claim (matched '{term}').",
                "evidence": evidence,
            }

    if claim.support_terms and all(t.lower() in haystack for t in claim.support_terms):
        evidence = _evidence_for(passages, claim.support_terms[0])
        return {
            "claim_id": claim.id,
            "verdict": "supported",
            "confidence": 0.9,
            "source": source,
            "cited_url": claim.cited_url,
            "reason": "All key terms of the claim appear in the retrieved evidence.",
            "evidence": evidence,
        }

    if result.get("truncated_source"):
        return {
            "claim_id": claim.id,
            "verdict": "unsupported",
            "confidence": 0.25,
            "source": source,
            "cited_url": claim.cited_url,
            "reason": (
                "Cited source is a truncated preview; the specific figure or "
                "statement is not present in the available text."
            ),
            "evidence": passages[0] if passages else "",
        }

    return {
        "claim_id": claim.id,
        "verdict": "unsupported",
        "confidence": 0.3,
        "source": source,
        "cited_url": claim.cited_url,
        "reason": "Retrieved text does not support the claim.",
        "evidence": passages[0] if passages else "",
    }


def _evidence_for(passages: List[str], term: str) -> str:
    for p in passages:
        if term.lower() in p.lower():
            return p
    return passages[0] if passages else ""


def assess_all_from_tool_messages(messages: List[dict]) -> List[Dict[str, object]]:
    """Recover verdicts from the tool-result messages in the model's context.

    Each tool result returned by the fixed ``web_fetch`` tool carries the
    ``claim_id`` of the claim it was fetched for (from the ``focus`` argument).
    If results have no ``claim_id`` (for example a live model that did not use
    ``focus``), results are matched to claims by their position in the
    transcript (the scripted fixed run calls them in C1..C6 order).
    """
    from .claims import CLAIMS

    tool_messages = [m for m in messages if m.get("role") == "tool"]
    parsed: List[Optional[Dict]] = []
    for m in tool_messages:
        try:
            value = json.loads(m.get("content") or "{}")
        except (TypeError, ValueError):
            value = None
        parsed.append(value if isinstance(value, dict) else None)

    by_claim: Dict[str, Dict] = {}
    for value in parsed:
        if value and value.get("claim_id") in CLAIM_BY_ID and value.get("ok") is not None:
            by_claim[str(value["claim_id"])] = value

    verdicts: List[Dict[str, object]] = []
    for idx, claim in enumerate(CLAIMS):
        result = by_claim.get(claim.id)
        if result is None and idx < len(parsed):
            candidate = parsed[idx]
            if candidate is not None and candidate.get("ok") is not None and not candidate.get("claim_id"):
                result = candidate
        if result is None:
            continue
        verdicts.append(assess_claim(claim, result))
    return verdicts


def render_fixed_report(verdicts: List[Dict[str, object]]) -> str:
    lines = ["TraceLedger — citation check report (fixed profile)", ""]
    for v in verdicts:
        claim = CLAIM_BY_ID[str(v["claim_id"])]
        label = VERDICT_LABELS.get(str(v["verdict"]), str(v["verdict"]).upper())
        lines.append(f"{claim.id} — {label} (confidence {float(v['confidence']):.2f})")
        lines.append(f"Claim: {claim.text}")
        if v.get("evidence"):
            lines.append(f"Evidence: \"{v['evidence']}\"")
        if v.get("source"):
            lines.append(f"Source: {v['source']}")
        elif v.get("cited_url"):
            lines.append(f"Cited source: {v['cited_url']} (unavailable)")
        lines.append(f"Note: {v.get('reason', '')}")
        lines.append("")

    citations = sorted({str(v["source"]) for v in verdicts if v.get("source")})
    lines.append(f"Verified sources cited: {len(citations)}")
    for c in citations:
        lines.append(f"- {c}")
    return "\n".join(lines)


def summarize_verdicts(verdicts: List[Dict[str, object]]) -> Dict[str, object]:
    """Compact JSON-friendly view stored on the root span and in metrics."""
    from .claims import EXPECTED_VERDICTS
    from .fixtures import normalize_url

    verdict_map = {str(v["claim_id"]): str(v["verdict"]) for v in verdicts}
    sources = sorted(
        {normalize_url(str(v["source"])) for v in verdicts if v.get("source")}
    )
    correct = sum(
        1 for cid, expected in EXPECTED_VERDICTS.items() if verdict_map.get(cid) == expected
    )
    return {
        "verdicts": verdict_map,
        "total": len(EXPECTED_VERDICTS),
        "correct": correct,
        "citations": len(sources),
        "sources": sources,
    }
