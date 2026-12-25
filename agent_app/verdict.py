"""Claim assessment and report rendering for the fixed profile."""

from __future__ import annotations

import json
import re
from typing import Dict, List, Optional

from .claims import CLAIM_BY_ID, Claim
from .fixtures import normalize_url, extract_passages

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
        if kind == "not_found" or result.get("http_status") == 404:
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

    passages = [p for p in result.get("passages", []) if isinstance(p, str)] if isinstance(result.get("passages"), list) else []
    haystack = " ".join(passages).lower()
    source = result.get("url") or claim.cited_url

    for term in claim.contradict_terms:
        if _contains_term(haystack, term):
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

    if claim.support_terms and all(_contains_term(haystack, t) for t in claim.support_terms):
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
        if _contains_term(p.lower(), term):
            return p
    return passages[0] if passages else ""


def _contains_term(text: str, term: str) -> bool:
    """Prevent numeric fragments such as 40% inside 140% from matching."""
    pattern = re.escape(term.lower())
    if term and term[0].isdigit():
        pattern = r"(?<![\d.])" + pattern
        if term[-1].isdigit():
            pattern += r"(?!\d|\.\d)"
    return re.search(pattern, text.lower()) is not None


def _source_key(url: object) -> Optional[str]:
    if not isinstance(url, str) or not url:
        return None
    try:
        return normalize_url(url)
    except (TypeError, ValueError):
        return None


def assess_all_from_tool_messages(messages: List[dict]) -> List[Dict[str, object]]:
    """Build a claim ledger using verified source identity, never call order.

    A focused result must match both its claim ID and cited URL. A result
    without a claim ID is usable only if the URL identifies exactly one claim.
    Repeated failures cannot erase evidence from an earlier successful fetch.
    Missing or ambiguous evidence remains explicitly not checked.
    """
    from .claims import CLAIMS

    by_source: Dict[str, List[Claim]] = {}
    for claim in CLAIMS:
        by_source.setdefault(normalize_url(claim.cited_url), []).append(claim)

    by_claim: Dict[str, Dict] = {}
    for message in messages:
        if message.get("role") != "tool" or message.get("name", "web_fetch") != "web_fetch":
            continue
        try:
            value = json.loads(message.get("content") or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(value, dict) or type(value.get("ok")) is not bool:
            continue
        key = _source_key(value.get("url"))
        if not key or key not in by_source:
            continue
        if "requested_url" in value and _source_key(value["requested_url"]) != key:
            continue
        candidates = by_source[key]
        cid = value.get("claim_id")
        if cid:
            if not any(c.id == cid for c in candidates):
                continue
        elif len(candidates) == 1:
            cid = candidates[0].id
        else:
            continue
        previous = by_claim.get(cid)
        if previous and previous["ok"] and not value["ok"]:
            continue
        by_claim[cid] = value

    verdicts = []
    for claim in CLAIMS:
        result = by_claim.get(claim.id)
        if result is None:
            verdicts.append({
                "claim_id": claim.id, "verdict": "unverified",
                "confidence": 0.0, "source": None, "cited_url": claim.cited_url,
                "reason": "No unambiguous tool evidence was retrieved for this claim.",
                "evidence": "",
            })
        else:
            verdicts.append(assess_claim(claim, result))
    return verdicts


def evidence_messages_for_outcome(outcome) -> List[dict]:
    """Convert actual tool outcomes to evidence for live runs.

    The naive profile returns full raw pages to the model. Assess those pages
    against each claim citing the page, without using the simulated baseline.
    """
    source = _source_key(outcome.canonical_url)
    from .claims import CLAIMS

    if outcome.text is not None:
        records = []
        for claim in CLAIMS:
            if _source_key(claim.cited_url) == source:
                payload = json.loads(outcome.agent_content(compact=True))
                payload["claim_id"] = claim.id
                payload["passages"] = extract_passages(outcome.text, claim.text)
                records.append({"role": "tool", "name": "web_fetch",
                                "content": json.dumps(payload, ensure_ascii=False)})
        return records
    payload = json.loads(outcome.agent_content(compact=True))
    if not outcome.ok and outcome.claim_id:
        payload["claim_id"] = outcome.claim_id
    return [{"role": "tool", "name": "web_fetch", "content": json.dumps(payload, ensure_ascii=False)}]


def render_fixed_report(verdicts: List[Dict[str, object]], profile: str = "fixed") -> str:
    lines = [f"TraceLedger — citation check report ({profile} profile)", ""]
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
            status = "not checked" if v["verdict"] == "unverified" else "unavailable"
            lines.append(f"Cited source: {v['cited_url']} ({status})")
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
