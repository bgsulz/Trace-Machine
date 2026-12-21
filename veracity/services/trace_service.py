from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import joinedload

from ..analyzers.context import AnalysisContext
from ..analyzers.hash_utils import current_facts, is_distinctive, iter_neighbor_views
from ..models import ImageContainment, ImageRegistry
from .synthid_service import (
    GOOGLE_POSITIVE,
    NEGATIVE,
    OPENAI_POSITIVE,
    portal_counts_from_reports,
    portal_payload_from_counts,
)


_MATCH_METHOD_PRIORITY = {"hybrid": 0, "local": 1, "hash": 2}


def build_direct_and_distant_traces(
    context: AnalysisContext,
    *,
    analyzer_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    current_image = (
        ImageRegistry.query.options(
            joinedload(ImageRegistry.consensus),
            joinedload(ImageRegistry.facts),
            joinedload(ImageRegistry.synthid_reports),
        )
        .filter_by(id=context.registry_id)
        .first()
    )

    direct_items = _build_direct_items(current_image, analyzer_rows=analyzer_rows)
    c2pa_row = _find_analyzer_row(analyzer_rows, "c2pa") or {}
    distant_matches = _build_distant_matches(
        context,
        # This file's own registry entry is news only when another copy left
        # evidence there that this file doesn't have.
        include_copy=str(c2pa_row.get("status", "")).upper() == "SIMILAR",
    )

    return {
        "direct_items": direct_items,
        "distant_matches": distant_matches,
        "has_any": bool(direct_items or distant_matches),
    }


def _build_direct_items(
    current_image: ImageRegistry | None,
    *,
    analyzer_rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if current_image is None:
        return []

    items: list[dict[str, Any]] = []

    c2pa_facts = [
        str(fact.data)
        for fact in (current_image.facts or [])
        if getattr(fact, "analyzer", None) == "c2pa"
    ]
    if c2pa_facts:
        items.append(
            {
                "kind": "c2pa",
                "title": "Direct C2PA",
                "summary": f"{len(c2pa_facts)} direct C2PA fact{'s' if len(c2pa_facts) != 1 else ''}.",
                "details": c2pa_facts[:3],
            }
        )

    consensus = getattr(current_image, "consensus", None)
    if consensus is not None:
        vote_real = int(getattr(consensus, "vote_real", 0) or 0)
        vote_edited = int(getattr(consensus, "vote_edited", 0) or 0)
        vote_ai = int(getattr(consensus, "vote_ai", 0) or 0)
        total_votes = vote_real + vote_edited + vote_ai
        if total_votes > 0:
            items.append(
                {
                    "kind": "human",
                    "title": "Direct Consensus",
                    "summary": (
                        f"{total_votes} vote{'s' if total_votes != 1 else ''}: "
                        f"{vote_real} real / {vote_edited} edited / {vote_ai} AI."
                    ),
                    "details": [],
                }
            )

    synthid_reports = getattr(current_image, "synthid_reports", None) or []
    if synthid_reports:
        counts = portal_counts_from_reports(synthid_reports)
        total_reports = sum(counts.values())
        if total_reports > 0:
            items.append(
                {
                    "kind": "verification_portals",
                    "title": "Direct Verification Portal Reports",
                    "summary": (
                        f"{total_reports} report{'s' if total_reports != 1 else ''}: "
                        f"{counts[GOOGLE_POSITIVE]} Google positive / "
                        f"{counts[OPENAI_POSITIVE]} OpenAI positive / "
                        f"{counts[NEGATIVE]} negative."
                    ),
                    "details": _format_portal_details(counts),
                }
            )

    exif_row = _find_analyzer_row(analyzer_rows, "exif")
    if exif_row and str(exif_row.get("status", "")).upper() == "FOUND":
        findings = (exif_row.get("data") or {}).get("findings") or []
        finding_count = len(findings) if isinstance(findings, list) else 0
        items.append(
            {
                "kind": "exif",
                "title": "Direct AI Metadata",
                "summary": (
                    f"{finding_count} metadata finding{'s' if finding_count != 1 else ''}."
                ),
                "details": [],
            }
        )

    return items


def _build_distant_matches(
    context: AnalysisContext, *, include_copy: bool = False
) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    own_crops = _related_crops(context.registry_id)

    for neighbor_view in iter_neighbor_views(context, include_self=include_copy, include_local_payload=True):
        neighbor = neighbor_view["neighbor"]
        is_copy = neighbor_view["is_self_match"]
        c2pa_facts = current_facts(neighbor, "c2pa")
        # Votes and reports on a copy already count towards this image.
        vote_counts = None if is_copy else _extract_vote_counts(neighbor)
        verification_portals = None if is_copy else _extract_verification_portals(neighbor)
        if is_copy and not c2pa_facts:
            continue

        carried_type_count = sum(
            1
            for value in (c2pa_facts, vote_counts, verification_portals)
            if value is not None and value != []
        )
        # "Seen before" is worth saying on its own, except for crops made from
        # this image and flat images whose hashes match everything.
        if carried_type_count == 0 and (
            neighbor_view["id"] in own_crops
            or not is_distinctive(context.phash)
            or not is_distinctive(neighbor_view["phash"])
        ):
            continue

        method = str(neighbor_view["match_method"] or "hash").lower()

        distance = neighbor_view["display_distance"]
        if method == "local":
            distance = None

        created_at = neighbor_view["created_at"]
        matches.append(
            {
                "image_id": neighbor_view["id"],
                "is_copy": is_copy,
                "phash": neighbor_view["phash"],
                "whash": neighbor_view["whash"],
                "hash_display": neighbor_view["hash_display"],
                "distance": distance,
                "distance_phash": neighbor_view["phash_distance"],
                "distance_whash": neighbor_view["whash_distance"],
                "match_method": method,
                "match_method_label": neighbor_view["match_method_label"],
                "local": neighbor_view["local"],
                "c2pa_facts": c2pa_facts,
                "votes": vote_counts,
                "verification_portals": verification_portals,
                "sources": neighbor_view["sources"],
                "created_at": _iso_datetime(created_at),
                "_sort_method": _MATCH_METHOD_PRIORITY.get(method, 99),
                "_sort_types": carried_type_count,
                "_sort_time": _datetime_sort_key(created_at),
            }
        )

    matches.sort(
        key=lambda item: (
            not item["is_copy"],
            item["_sort_types"] == 0,
            item["_sort_method"],
            -item["_sort_types"],
            -item["_sort_time"],
        )
    )
    for item in matches:
        item.pop("_sort_method", None)
        item.pop("_sort_types", None)
        item.pop("_sort_time", None)
    return matches


def _related_crops(registry_id: int | None) -> set[int]:
    """Images cropped from this one, and the ones it was cropped from."""
    if registry_id is None:
        return set()
    links = ImageContainment.query.filter(
        (ImageContainment.parent_id == registry_id) | (ImageContainment.child_id == registry_id)
    )
    return {link.child_id if link.parent_id == registry_id else link.parent_id for link in links}


def _extract_vote_counts(neighbor) -> dict[str, int] | None:
    consensus = getattr(neighbor, "consensus", None)
    if consensus is None:
        return None
    vote_real = int(getattr(consensus, "vote_real", 0) or 0)
    vote_edited = int(getattr(consensus, "vote_edited", 0) or 0)
    vote_ai = int(getattr(consensus, "vote_ai", 0) or 0)
    total_votes = vote_real + vote_edited + vote_ai
    if total_votes <= 0:
        return None
    return {
        "vote_real": vote_real,
        "vote_edited": vote_edited,
        "vote_ai": vote_ai,
        "total_votes": total_votes,
    }


def _extract_verification_portals(neighbor) -> dict[str, object] | None:
    synthid = getattr(neighbor, "synthid", None)
    if synthid is None:
        return None
    counts = {
        GOOGLE_POSITIVE: int(getattr(synthid, GOOGLE_POSITIVE, 0) or 0),
        OPENAI_POSITIVE: int(getattr(synthid, OPENAI_POSITIVE, 0) or 0),
        NEGATIVE: int(getattr(synthid, NEGATIVE, 0) or 0),
    }
    total = sum(counts.values())
    if total <= 0:
        return None
    payload = portal_payload_from_counts(counts)
    payload["total"] = total
    return payload


def _format_portal_details(counts: dict[str, int]) -> list[str]:
    return [
        f"Google positive: {counts[GOOGLE_POSITIVE]}",
        f"OpenAI positive: {counts[OPENAI_POSITIVE]}",
        f"Negative: {counts[NEGATIVE]}",
    ]


def _find_analyzer_row(
    analyzer_rows: list[dict[str, Any]] | None,
    slug: str,
) -> dict[str, Any] | None:
    if not analyzer_rows:
        return None
    for row in analyzer_rows:
        if row.get("slug") == slug:
            return row
    return None


def _datetime_sort_key(value: Any) -> float:
    if isinstance(value, datetime):
        return value.timestamp()
    return 0.0


def _iso_datetime(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return ""
