from __future__ import annotations

from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, url_for

from ... import csrf, limiter
from ...services.analysis_service import history_entry, prepared_rows
from ...services.batch_service import MAX_BATCH_ITEMS, check_item, process_batch
from ...services.openai_verify_service import remember_owner
from ...services.lookup_service import lookup_urls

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
        item["rows"] = prepared_rows(analysis_id, item["metadata"], mini=True)
        item["recent"] = history_entry(analysis_id, item["metadata"])


def register_batch_api_routes(bp: Blueprint) -> None:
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
            recent=item.get("recent"), error=item["error"],
        )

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
