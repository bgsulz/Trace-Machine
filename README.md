# Trace Machine 2.0

Trace Machine shows what an image file contains, what turned up on related images and what people reported. It never assigns an authenticity score.

## Run locally

On Windows, install [uv](https://docs.astral.sh/uv/) once (`scoop install uv`), then:

```powershell
.\dev          # start the app and open it in a browser
.\dev test     # run the tests
.\dev reset    # erase the development data
```

The first run sets up its own Python and packages in `.venv-dev`, and later runs update them when `requirements.txt` changes. There is no database server or `.env` to configure. Development data lives in `instance/dev`, apart from any real database. Code changes reload the app. The watermark model (about 95 MB) downloads in the background the first time it's needed.

In development, rate limits and the automatic OpenAI check are off. Use the setup below to test those, or anything specific to Postgres.

The frontend runs directly from Flask, with no Node install, bundler, external font or CDN required.

### Run with Postgres

Production uses Postgres. To match it, use Python 3.13 or 3.14 in a virtual environment with `requirements.txt` installed. Copy `.env.example` to `.env`, point `DATABASE_URL` at a running development database and set a unique `SECRET_KEY`. Then:

```powershell
python -m flask --app run db upgrade
python run.py
```

Open http://127.0.0.1:5000/. Set `INVISIBLE_WATERMARK_DECODERS=none` to skip the watermark model, or fetch it in advance with `python -m flask --app run download-models`.

## Using the workspace

- Every report opens with one sentence that quotes the file and names the source of the claim. Checks that found nothing share one row. If there are no clues, the report suggests what to try next.
- Choose a file, drop or paste an image, enter an image link or try one of the two examples. Dropping or pasting works on every page, and several files at once open as a batch. A file preview is available as soon as the browser decodes it. Links and unsupported formats need a server preview.
- Zoom and pan the image, select a region with **Crop**, or drag on the image with a mouse. Move the selection with arrow keys and resize with Shift + arrows. Each side must be at least 150 pixels. **Check selection** creates a new PNG. When an image looks like a screenshot or has caption bars, **Check just the picture** selects the picture inside. A selection made during the initial check waits until the original finishes.
- Switch between the original and crops using the thumbnail strip. **Compare** keeps the current view on the left. Choose, paste or drop a second image, or select one from **History**. Local comparison files stay in the browser. Comparing a direct image link loads it from its host. **Slide between** puts one image over the other, zooming moves both together, and crops line up with their original.
- **Batch check** accepts up to 10 files and image links together. Choose multiple files, drop or paste images, and enter one link per line. Review the queue before starting. Repeated links run once. Results appear in place as each check finishes, then sort so images with clues come first. A finished batch gets its own link, and technical mode adds a CSV export. Neither includes filenames. Opening a full report in another tab lets the batch keep running. With JavaScript disabled the request size limit applies to the whole form.
- **History** shows the last 20 images checked or opened in this browser. Checking the same file again moves the latest report to the top, even when switching between a file and a link. A change to the file’s metadata counts as a different image.
- Open a finding to learn more. **Technical details** reveals analyzer names, raw records, hashes and JSON export. Print reports start with a plain-language summary. Expand the technical section before printing to include it.
- **Ask Google or Meta** copies the image, opens the company's checker and asks what it said. Finding nothing with one checker doesn't replace what another one found.
- **Other sources** separates provider checks and community opinions from evidence found in the file. Sending an image to OpenAI for an automated check requires an explicit click and a configured server key.

## What gets saved

Standard checks, including batches, save the image and results in the server's analysis cache and add fingerprints to the matching registry. Links can also be stored as sources. Anyone with a report link can access the image. Browser history stores report IDs, the headline finding, deletion keys, timestamps, crop groupings, file fingerprints (SHA-256), format and dimensions. It omits filenames, source URLs and image bytes. Clearing history leaves saved reports intact.

**Delete** on a report, or **Remove** in History, erases the stored image and report, including its crops and earlier checks of the same file. Fingerprints, votes and records in the registry stay, so copies can still be recognized. Only the browser that ran a check can delete it. The browser keeps a key made from `SECRET_KEY`, so changing `SECRET_KEY` makes existing keys useless. Report pages never contain the key.

**Private** applies to a single-image investigation, including its crops. The server processes the bytes without creating a registry entry, source, fact, containment, report, cached preview or history entry. Private checks skip matching, community features, remote credentials and provider checks. They still fetch the supplied URL when you submit a link. They are not an offline mode. Normal server request handling, including temporary upload buffering, still applies. The browser asks before you leave, because leaving discards the private check. The page remembers whether you last chose **Private**.

Batch checks store a list of report IDs in `instance/batches`. Batch checks, embedded reports and legacy analysis links use standard storage. No account or new database migration is required for v2.

## Implementation

- The interactive form posts to `/check`. The response is newline-delimited JSON with an image event, individual rendered check sections in completion order and a final event with matches, crop suggestions and report actions. Keep response buffering off for this endpoint when configuring a reverse proxy.
- Flask runs the existing analyzers in parallel. Shared reports reuse cached results on page load. Batch and embedded views include completed checks in their initial HTML.
- The presentation layer describes each result in plain language. The technical view uses the same underlying row. New analyzers must explicitly opt into the private allowlist after their storage and network behavior has been reviewed.
- Browser modules manage the preview, selection, comparison and in-tab views. HTMX 2.0.8 is vendored with its license for votes, retries and provider actions.
- Existing analysis, mini, batch, lookup, voting and export routes remain available. The JSON report format retains its own version number.

## Tests

```powershell
.\dev test                                  # everything, in parallel
.\dev test tests/test_synthid.py -v         # one file, with any pytest options
```

Tests use temporary application directories, SQLite and simulated provider responses. Browser checks should use a disposable development database and bundled images. Try a standard check, a private one, a crop, a comparison, an invalid upload and a report reload. Also check the technical switch, keyboard controls, history, batch and compact views.
