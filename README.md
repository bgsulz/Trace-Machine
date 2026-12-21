# Trace Machine 2.0

Trace Machine shows what an image file contains, what turned up on related images and what people reported. It never assigns an authenticity score.

## Run locally

Use Python 3.13 or 3.14 and a virtual environment. The frontend runs directly from Flask, with no Node install, bundler, external font or CDN required.

For a fresh checkout on Windows, run the following in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Keep an existing local environment file if you have one. Set `DATABASE_URL` to a development database and set a unique `SECRET_KEY`. Use the existing migration history to initialize a new database.

```powershell
.\.venv\Scripts\python.exe -m flask --app run db upgrade
.\.venv\Scripts\python.exe run.py
```

Open http://127.0.0.1:5000/. For a lightweight local check, set `INVISIBLE_WATERMARK_DECODERS=none`. The default TrustMark decoder needs model files. You can fetch them in advance with `python -m flask --app run download-models`.

## Using the workspace

- Choose a file, drop or paste an image, enter an image link or try one of the two examples. A file preview is available as soon as the browser decodes it. Links and unsupported formats need a server preview.
- Zoom and pan the image, select a region with **Crop**, or drag on the image with a mouse. Move the selection with arrow keys and resize with Shift + arrows. Each side must be at least 150 pixels. **Check selection** creates a new PNG. A selection made during the initial check waits until the original finishes.
- Switch between the original and crops using the thumbnail strip. **Compare** shows another view or a local file side by side. Selecting a comparison file alone never uploads it. Comparing an online match loads it from its source.
- Open a finding to learn more. **Technical details** reveals analyzer names, raw records, hashes and JSON export. Print reports start with a plain-language summary. Expand the technical section before printing to include it.
- **Other sources** separates provider checks and community opinions from evidence found in the file. Sending an image to OpenAI for an automated check requires an explicit click and a configured server key.

## What gets saved

Standard checks save the image and results in the server's analysis cache and add fingerprints to the matching registry. Links can also be stored as sources. Anyone with a report link can access the image. The browser remembers up to 20 recent interactive report IDs, timestamps and crop groupings. Clearing history removes those local references. It does not delete shared reports or registry entries.

**Private check** applies to a single-image investigation, including its crops. The server processes the bytes without creating a registry entry, source, fact, containment, report, cached preview or history entry. Private checks skip matching, community features, remote credentials and provider checks. They still fetch the supplied URL when you submit a link. They are not an offline mode. Normal server request handling, including temporary upload buffering, still applies. Reloading the page discards the private workspace.

Batch checks, embedded reports and legacy analysis links use standard storage. No account or new database migration is required for v2.

## Implementation

- The interactive form posts to `/check`. The response is newline-delimited JSON with an image event, individual rendered check sections in completion order and a final event with matches, crop suggestions and report actions. Keep response buffering off for this endpoint when configuring a reverse proxy.
- Flask runs the existing analyzers in parallel. Shared reports reuse cached results on page load. Batch and embedded views include completed checks in their initial HTML.
- The presentation layer describes each result in plain language. The technical view uses the same underlying row. New analyzers must explicitly opt into the private allowlist after their storage and network behavior has been reviewed.
- Browser modules manage the preview, selection, comparison and in-tab views. HTMX 2.0.8 is vendored with its license for votes, retries and provider actions.
- Existing analysis, mini, batch, lookup, voting and export routes remain available. The JSON report format retains its own version number.

## Tests

Run the suite from the repository root. Restrict collection to the tests directory.

```powershell
.\.venv\Scripts\python.exe -m pytest tests
```

Tests use temporary application directories, SQLite and simulated provider responses. Browser checks should use a disposable development database and bundled images. Try a standard check, a private one, a crop, a comparison, an invalid upload and a report reload. Also check the technical switch, keyboard controls, history, batch and compact views.
