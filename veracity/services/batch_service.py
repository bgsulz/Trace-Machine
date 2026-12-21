"""Run independent standard checks. Keep filenames out of shared reports."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from flask import copy_current_request_context
from PIL import Image
from werkzeug.datastructures import FileStorage

from .. import db, ingestion
from ..analysis_cache import store_analysis_payload
from ..analyzers.manager import get_active_analyzers
from ..registry import prepare_analysis_context
from . import voting_service
from .analysis_service import _prime_analyzer_rows, analysis_metadata, finish_analysis
from .remote_image_service import fetch_remote_image

logger = logging.getLogger(__name__)
MAX_BATCH_ITEMS = 10


def check_item(item: str | FileStorage) -> dict:
    url = item if isinstance(item, str) else None
    result = {
        "url": url,
        "filename": None,
        "analysis_id": None,
        "error": None,
    }
    try:
        if url is not None:
            if not url.lower().startswith(("http://", "https://")):
                raise ingestion.IngestionError("Invalid URL format. Use a link starting with http:// or https://.")
            fetched = fetch_remote_image(url)
            data, mime = fetched.image_bytes, fetched.mime_type
        else:
            result["filename"] = (item.filename or "Uploaded image").replace("\\", "/").rsplit("/", 1)[-1]
            data = item.read()
            ingestion.validate_image_bytes(data)
            mime = ingestion.sniff_mime_type(data, item.mimetype)

        context = prepare_analysis_context(data)
        voting_service.persist_source_url(context.phash, url)
        metadata = analysis_metadata(context, mime, "url" if url else "file", url, None)
        if url:
            metadata["image_url"] = fetched.fetch_url
            metadata["full_res_url"] = None if fetched.upgraded else fetched.full_res_url
        analysis_id = store_analysis_payload(None, data, metadata)
        rows = _prime_analyzer_rows(analysis_id, context, get_active_analyzers())
        finish_analysis(analysis_id, context, metadata, rows)
        result.update(analysis_id=analysis_id, metadata=metadata)
    except ingestion.IngestionError as exc:
        result["error"] = str(exc)
    except Image.DecompressionBombError:
        result["error"] = "This image is too large to open."
    except Exception:
        db.session.rollback()
        logger.exception("Batch item failed")
        result["error"] = "This image could not be checked. Try another copy."
    return result


def process_batch(items: list[str | FileStorage]) -> list[dict]:
    """Form fallback. Keep input order even when individual items fail."""
    # SQLite serializes writes. In-memory databases also share a single
    # connection, so one worker's rollback could undo another's new report.
    if len(items) < 2 or db.engine.dialect.name == "sqlite":
        return [check_item(item) for item in items]
    with ThreadPoolExecutor(max_workers=5, thread_name_prefix="batch") as pool:
        jobs = [pool.submit(copy_current_request_context(check_item), item) for item in items]
        return [job.result() for job in jobs]
