"""One request per check. Only shared checks have a registry or a permalink."""

import base64
import json
from io import BytesIO

from flask import Response, current_app, render_template, stream_with_context, url_for
from PIL import Image

from .. import ingestion
from ..analysis_cache import store_analysis_payload, store_cached_analyzer_row
from ..analyzers.context import AnalysisContext
from ..analyzers.manager import get_active_analyzers, iter_analyzer_rows
from ..registry import prepare_analysis_context
from ..web.findings import check_title
from . import openai_verify_service, voting_service
from .analysis_service import (
    _prepare_row_for_render,
    analysis_metadata,
    finish_analysis,
    report_context,
)
from .containment_service import save_containment_link
from .ownership import delete_key
from .preview_service import render_display_jpeg

# New plugins must explicitly opt in to running without a registry.
PRIVATE_CHECKS = {"c2pa", "exif", "invisible"}


def _private_context(data):
    with Image.open(BytesIO(data)) as image:
        return AnalysisContext(data, "", "", None, [], *image.size)


def _preview(data, mime_type):
    if mime_type not in ingestion.BROWSER_DISPLAYABLE:
        data = render_display_jpeg(data)
        mime_type = "image/jpeg"
    return f"data:{mime_type};base64,{base64.b64encode(data).decode('ascii')}"


def stream_check(data, mime_type, *, private, url=None, crop_box=None,
                 parent_registry_id=None, upgraded=False):
    context = _private_context(data) if private else prepare_analysis_context(data)
    metadata = analysis_metadata(
        context, mime_type, "url" if url else "file", None if private else url, crop_box
    )
    analysis_id = None
    if not private:
        voting_service.persist_source_url(context.phash, url)
        if crop_box and parent_registry_id:
            try:
                save_containment_link(parent_registry_id, context.registry_id, crop_box)
            except Exception:
                current_app.logger.exception("Failed to save containment link")
        analysis_id = store_analysis_payload(None, data, metadata)
        # Flask saves the session before the first response byte goes out.
        openai_verify_service.remember_owner(analysis_id)

    specs = [s for s in get_active_analyzers() if not private or s.slug in PRIVATE_CHECKS]

    def events():
        preview = None
        if not private:
            preview = url_for("main.serve_analysis_preview", analysis_id=analysis_id)
        elif url or crop_box or mime_type not in ingestion.BROWSER_DISPLAYABLE:
            # Private uploads normally use the browser's own object URL.
            preview = _preview(data, mime_type)
        yield dict(kind="image", preview=preview, upgraded=upgraded, total=len(specs),
                   pending={spec.slug: check_title(spec.slug, spec.name) for spec in specs})

        rows = {}
        for row in iter_analyzer_rows(context, specs):
            slug = row["slug"]
            if analysis_id:
                store_cached_analyzer_row(analysis_id, slug, row)
            rows[slug] = row
            _prepare_row_for_render(row, metadata, None, analysis_id)
            yield dict(
                kind="check", slug=slug,
                html=render_template("partials/analyzer_row.html", row=row),
            )

        finish_analysis(analysis_id, context, metadata, list(rows.values()))
        view = report_context(analysis_id, metadata)
        # Results arrive in any order. The finished report always uses one.
        view["rows"] = {spec.slug: rows[spec.slug] for spec in specs}
        yield dict(
            kind="done", id=analysis_id,
            # Only the browser that ran the check gets the key to delete it.
            recent=view["recent"] and {**view["recent"], "key": delete_key(analysis_id)},
            link=url_for("main.view_analysis", analysis_id=analysis_id) if analysis_id else None,
            regions=render_template("partials/regions.html", **view),
            details=render_template("partials/image_details.html", **view),
            matches=render_template("partials/analysis_table.html", **view),
            actions=render_template("partials/report_actions.html", can_delete=True, **view),
            summary=render_template("partials/summary.html", **view),
            file_checks=render_template("partials/file_checks.html", **view),
            overview=render_template("partials/evidence_summary.html", **view),
        )

    return Response(
        stream_with_context(json.dumps(event) + "\n" for event in events()),
        mimetype="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
