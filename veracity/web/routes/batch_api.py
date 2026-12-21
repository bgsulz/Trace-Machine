from __future__ import annotations

import csv
import io
from collections.abc import Callable

from flask import Blueprint, abort, current_app, flash, jsonify, make_response, redirect, render_template, request, url_for

from ... import csrf, limiter
from ...services.analysis_service import history_entry, prepared_rows
from ...services.batch_service import MAX_BATCH_ITEMS, check_item, load_batch, process_batch, save_batch
from ...services.lookup_service import lookup_urls
from ...services.openai_verify_service import remember_owner
from ...services.ownership import delete_key
from ..findings import describe, summarize

MAX_LOOKUP_URLS = 50


def _items():
    files = [upload for upload in request.files.getlist("files") if upload.filename]
    links = [line.strip() for line in request.form.get("urls", "").splitlines() if line.strip()]
    return files, links


def _prepare_result(item):
    analysis_id = item["analysis_id"]
    if analysis_id:
        if not item["url"]:
            remember_owner(analysis_id)
        _add_report(item)
        item["recent"] = history_entry(analysis_id, item["metadata"])


def _add_report(item):
    item["rows"] = prepared_rows(item["analysis_id"], item["metadata"], mini=True)
    item["summary"] = summarize(item["rows"], crop=bool(item["metadata"].get("crop_box")))


def _csv_cell(value):
    """Spreadsheets run cells that start with these characters as formulas."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def register_batch_api_routes(bp: Blueprint, expired_response: Callable[[], object]) -> None:
    @bp.route("/batch")
    def batch():
        return render_template("batch.html", limit=MAX_BATCH_ITEMS,
                               max_bytes=current_app.config["MAX_CONTENT_LENGTH"])

    @bp.post("/batch")
    @limiter.limit("3/minute")
    def batch_submit():
        files, links = _items()
        if not files and not links:
            flash("Choose at least one image or paste an image link.")
            return redirect(url_for("main.batch"))
        items = [*files, *dict.fromkeys(links)]
        if len(items) > MAX_BATCH_ITEMS:
            flash(f"Maximum {MAX_BATCH_ITEMS} images per batch.")
            return redirect(url_for("main.batch"))

        results = process_batch(items)
        for item in results:
            _prepare_result(item)
        return render_template("batch_results.html", results=results)

    @bp.post("/batch/item")
    @limiter.limit("30/minute")
    def batch_item():
        # One request per item lets the browser show results as they finish
        # and keeps the existing request size limit per file.
        files, links = _items()
        index = request.form.get("index", 1, type=int)
        if len(files) + len(links) != 1 or not 1 <= index <= MAX_BATCH_ITEMS:
            return jsonify(error="Choose one image or link."), 400
        item = check_item((files or links)[0])
        _prepare_result(item)
        return jsonify(
            html=render_template("partials/batch_card.html", item=item, index=index),
            recent=item.get("recent") and {**item["recent"], "key": delete_key(item["analysis_id"])},
            error=item["error"],
        )

    @bp.post("/batch/save")
    @limiter.limit("20/minute")
    def batch_save():
        batch_id = save_batch(request.form.getlist("id"), request.form.get("failed", 0, type=int))
        if not batch_id:
            return jsonify(error="These results couldn't be saved."), 400
        return jsonify(url=url_for("main.batch_view", batch_id=batch_id))

    @bp.get("/batch/<batch_id>")
    def batch_view(batch_id):
        saved = load_batch(batch_id)
        if saved is None:
            return expired_response()
        results, missing = saved
        for item in results:
            _add_report(item)
        return render_template("batch_results.html", results=results, missing=missing, batch_id=batch_id)

    @bp.get("/batch/<batch_id>.csv")
    def batch_csv(batch_id):
        saved = load_batch(batch_id)
        if saved is None:
            abort(404)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["report", "source", "width", "height", "type", "summary", "detail",
                         "signed_record", "details", "watermarks", "checkers", "votes", "phash", "sha256"])
        for item in saved[0]:
            _add_report(item)
            meta, rows = item["metadata"], item["rows"]
            writer.writerow(map(_csv_cell, [
                url_for("main.view_analysis", analysis_id=item["analysis_id"], _external=True), item["url"],
                meta.get("image_width"), meta.get("image_height"), meta.get("mime_type"),
                item["summary"].headline, item["summary"].detail,
                *(describe(rows[slug]).message if slug in rows else ""
                  for slug in ("c2pa", "exif", "invisible", "synthid", "human")),
                meta.get("phash"), meta.get("file_hash"),
            ]))
        # The byte order mark makes Excel read accents correctly.
        response = make_response("\ufeff" + output.getvalue())
        response.mimetype = "text/csv"
        response.headers["Content-Disposition"] = f"attachment; filename=trace-machine-batch-{batch_id[:8]}.csv"
        return response

    @bp.route("/api/lookup", methods=["POST"])
    @csrf.exempt
    @limiter.limit("30/minute")
    @limiter.limit("500/hour", key_func=lambda: "global")
    def api_lookup():
        data = request.get_json(silent=True)
        if not data or not isinstance(data.get("urls"), list):
            return jsonify({"error": "Request body must be JSON with a 'urls' array."}), 400

        urls = data["urls"]
        if len(urls) > MAX_LOOKUP_URLS:
            return jsonify({"error": f"Maximum {MAX_LOOKUP_URLS} URLs per request."}), 400

        # Filter to strings only
        urls = [u for u in urls if isinstance(u, str) and u]

        results = lookup_urls(urls)
        return jsonify({"results": results})
