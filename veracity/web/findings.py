"""Say what the checks found, in the file's own words, without a verdict.

``describe`` covers one check. ``summarize`` turns a whole report into the
sentence at the top. Both quote what a file says about itself. Neither decides
whether that's true, and votes never reach the summary.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .file_details import camera_name, day, prompt_text, software_name, taken_on, tool_claim
from .ui import status_ui

TITLES = {
    "c2pa": "Signed record",
    "exif": "Camera and app details",
    "invisible": "Hidden watermarks",
    "synthid": "Ask Google or Meta",
    "human": "What people think",
}
# Everything else in a report comes from other people or companies.
FILE_CHECKS = ("c2pa", "exif", "invisible")
_PLAIN_FIELDS = {"Dimensions", "File type", "Color mode"}


def check_title(slug, fallback=""):
    return TITLES.get(slug, fallback)


@dataclass(frozen=True)
class Finding:
    title: str
    message: str
    explanation: str = ""
    state: str = "found"
    label: str = "Found"


@dataclass(frozen=True)
class Summary:
    headline: str
    detail: str = ""
    # A few words for History and batches.
    short: str = ""
    # Whether anything turned up. Decides which next steps make sense.
    clue: bool = True
    also: list[str] = field(default_factory=list)


def _signed_fact(text):
    """Split a stored "Signed by X · Product (… signal)" fact."""
    match = re.match(r"Signed by (.+?)(?: · (.+?))?(?: \(([^()]*signal[^()]*)\))?$", text or "")
    if not match:
        return "", False
    return match[1], "AI" in (match[3] or "")


def _signer(data):
    signer = str(data.get("signer") or "")
    return "" if signer.lower() in {"", "unknown", "unknown signer"} else signer


def _ai_use(data):
    if "ai_use" in data:
        return data["ai_use"]
    # Reports saved before the whole history was read.
    return "used" if "ai" in (data.get("origin_signals") or []) else ""


def _ai_software(data):
    """The tool a record credits with the AI step, such as GPT-4o."""
    for record in data.get("history") or []:
        for action in record["actions"]:
            if action.get("origin_signal") == "ai" and action.get("software_agent"):
                return action["software_agent"]
    return data.get("producer") or ""


def _trust_note(data):
    trust = data.get("trust_assessment") or {}
    if data.get("signature_status") == "invalid":
        return "The signature failed verification."
    if trust.get("durability") == "expired_no_tsa":
        return "The signing certificate has expired, so we can't confirm who signed it."
    if trust.get("durability") == "revoked":
        return "The signing certificate was revoked."
    if trust.get("overall_severity") != "good" or data.get("signature_status") != "valid":
        return "We couldn't fully verify the record."
    return ""


def record_steps(data):
    """The steps a signed record lists, oldest first, for the simple view."""
    records = data.get("history") or [{"role": "image", "actions": data.get("actions") or []}]
    steps, routine = [], []
    for record in records:
        for action in record["actions"]:
            name = action.get("action_display")
            if not name:
                continue
            text = name + (" with AI" if action.get("origin_signal") == "ai" else "")
            if agent := action.get("software_agent"):
                text += f" · {agent}"
            if record["role"] == "part":
                text = f"Added picture: {text[0].lower()}{text[1:]}"
            # Opening and converting a file says nothing about the picture.
            quiet = action.get("action") in {"c2pa.opened", "c2pa.converted", "c2pa.transcoded"}
            (routine if quiet else steps).append(text)
    return list(dict.fromkeys(steps or routine))


def _describe_c2pa(row, data, title):
    status = row["status"]
    if status == "REFERENCED":
        private = (row.get("context") or {}).get("private")
        return Finding(title, "This file links to a signed record.",
                       "Private checks skip links inside the file." if private
                       else "We couldn't read the linked record.", "action", "Couldn't read")
    if status == "SIMILAR":
        matches = data.get("matches") or []
        copy = next((m for m in matches if m.get("is_self_match")), None)
        signer, ai = _signed_fact((copy or (matches or [{}])[0]).get("fact_data"))
        names = f" The record names {signer} as the signer." if signer else ""
        if ai:
            names += " It says AI was involved."
        if copy:
            return Finding(title, "Not in this file, but a matching copy has one." + names,
                           "We checked that copy earlier. Saving or sharing a picture often removes its record.",
                           "related", "On a matching copy")
        return Finding(title, "Not in this file, but a similar image has one." + names,
                       "That record belongs to another file. See Similar images below.",
                       "related", "On a similar image")
    if status != "FOUND":
        return Finding(title, "No signed record found.",
                       "Taking a screenshot or saving a new copy can remove one.",
                       "none", "Nothing found")

    signer, use, software = _signer(data), _ai_use(data), _ai_software(data)
    message = f"The record names {signer} as the signer." if signer else "The file contains a signed record."
    tool = f" ({software})" if software else ""
    message += {
        "made": f" It says the image was made with AI{tool}.",
        "used": f" It says AI was used to make or change the image{tool}.",
        "part": f" It says part of the image was made with AI{tool}.",
    }.get(use, "")
    if not use and "camera" in (data.get("origin_signals") or []):
        message += " It says the image came from a camera."
    note = _trust_note(data) or (
        "A signature shows who signed the record. It can't confirm what happened in the scene."
    )
    return Finding(title, message, note)


def _describe_exif(row, data, title):
    claims = [tool_claim(finding) for finding in data.get("findings") or []]
    camera, software = camera_name(data), software_name(data)
    named = []
    if camera:
        named.append(f"Camera: {camera}.")
    if software and not claims:
        named.append(f"App: {software}.")
    if (camera or software) and (taken := taken_on(data)):
        named.append(f"Date taken: {taken}.")
    if claims:
        sentences = list(dict.fromkeys(sentence for _, _, sentence in claims))[:2]
        return Finding(title, " ".join(sentences + named),
                       "People and apps can change or remove these details.")
    if row["status"] == "FOUND":
        return Finding(title, "The file contains details associated with an AI tool.")
    if named:
        return Finding(title, " ".join(named),
                       "The camera or app saved these details. They can be changed.", label="Details found")
    fields = [f"{item['label']}: {item['value']}" for item in data.get("friendly_summary") or []
              if item["label"] not in _PLAIN_FIELDS]
    if fields:
        return Finding(title, ". ".join(fields[:2]) + ".",
                       "The camera or app saved these details. They can be changed.", label="Details found")
    return Finding(title, "No camera, app or AI tool details found.",
                   "Messaging and social apps often remove these details.", "none", "Nothing found")


def _watermark(data):
    """``(name, comes from an AI generator)`` for the first watermark."""
    for finding in data.get("findings") or []:
        if finding.get("label") == "Open DWT-DCT watermark":
            return str(finding.get("scheme") or "an AI image generator"), True
        if finding.get("label"):
            return str(finding["label"]), False
    return "", False


def _describe_human(data, title):
    totals = data.get("totals") or {}
    count = totals.get("total_votes", 0)
    return Finding(title, f"{count} vote{'s' if count != 1 else ''}." if count else "No votes yet.",
                   "These are people's opinions about this image and matching copies.",
                   "opinion", "Has votes" if count else "No votes")


def _describe_synthid(row, data, title):
    status, automated = row["status"], data.get("automated")
    if status == "MANUAL" and not automated:
        return Finding(title, "Not asked yet. Their free checkers can recognize pictures their own AI made.",
                       state="action", label="Not asked yet")
    if data.get("contested"):
        return Finding(title, "People reported conflicting answers.", state="related", label="Conflicting")
    if status == "CHECKED" and not automated:
        return Finding(title, row.get("summary") or "People asked, and nothing was found.",
                       state="related", label="Nothing found")
    ui = status_ui(status, "synthid")
    return Finding(title, row.get("summary", ""), state=ui["state"], label=ui["label"])


def describe(row):
    slug, status, data = row["slug"], row["status"], row.get("data") or {}
    title = check_title(slug, row["name"])
    ui = status_ui(status, slug)
    if status in {"NOT_RUN", "UNKNOWN", "LOADING"}:
        return Finding(title, "No result is available yet.", state="off", label="Not run")
    if ui["state"] in {"error", "off"}:
        return Finding(title, "This check failed." if ui["state"] == "error" else
                       "This check is unavailable.", state=ui["state"], label=ui["label"])
    if slug == "c2pa":
        return _describe_c2pa(row, data, title)
    if slug == "exif":
        return _describe_exif(row, data, title)
    if slug == "invisible":
        if status == "FOUND":
            name, generator = _watermark(data)
            message = "Hidden watermark found" + (f": {name}" if name else "")
            return Finding(title, message + (", an AI image generator." if generator else "."),
                           "" if generator else "It points to a record. It doesn't say how the image was made.")
        return Finding(title, "No watermark we can read.",
                       "This check knows only a few kinds of watermark.", "none", "Nothing found")
    if slug == "human":
        return _describe_human(data, title)
    if slug == "synthid":
        return _describe_synthid(row, data, title)
    return Finding(title, row.get("summary", ""), state=ui["state"], label=ui["label"])


def _c2pa_summary(data):
    signer, use, software = _signer(data), _ai_use(data), _ai_software(data)
    if data.get("signature_status") == "invalid":
        says = " The record says AI was involved." if use else ""
        return Summary(
            "This file has a signed record, but we couldn't verify it.",
            (f"The record names {signer}." if signer else "The record doesn't name a signer.") + says
            + " The signature failed verification, so treat what it says with care.",
            "Signed record we couldn't verify",
        )
    names = list(dict.fromkeys(name for name in (signer, software) if name))
    if len(names) == 2 and names[0].lower() in names[1].lower():
        names = names[1:]
    named = f"Its signed record names {' and '.join(names)}." if names else "It carries a signed record."
    detail = " ".join(filter(None, [named, _trust_note(data)]))
    by = f" · {software or signer}" if software or signer else ""
    if use == "made":
        return Summary("This file says it was made with AI.", detail, "Says it was made with AI" + by)
    if use == "used":
        return Summary("This file says AI was used to make or change it.", detail, "Says AI was used" + by)
    if use == "part":
        return Summary("This file says part of it was made with AI.", detail, "Says part was made with AI" + by)
    if "camera" in (data.get("origin_signals") or []):
        return Summary("This file says it came from a camera.", detail, "Says it came from a camera" + by)
    return Summary(f"This file has a signed record from {signer}." if signer else "This file has a signed record.",
                   detail if software and software != signer else _trust_note(data) or
                   "The record doesn't say whether AI was used.",
                   f"Signed record · {signer}" if signer else "Signed record")


def _ai_details_summary(data):
    claims = [tool_claim(finding) for finding in data.get("findings") or []]
    if not claims:
        return None
    # The clearest statement wins; a bare hint never becomes the headline.
    order = {"made": 0, "settings": 1, "used": 2, "part": 3, "": 4}
    use, name, sentence = min(claims, key=lambda claim: order[claim[0]])
    others = [claim[2] for claim in claims if claim[2] != sentence]
    caution = "These details can be changed."
    if use == "settings":
        headline = (f"This file contains details from {name}, an AI image tool." if name
                    else "This file contains details from an AI image tool.")
        extra = ["The words used to make it are included."] if prompt_text(data["findings"]) else others[:1]
        return Summary(headline, " ".join([*extra, caution]), f"AI tool details{f' · {name}' if name else ''}")
    headline = {
        "made": "This file says it was made with AI.",
        "used": "This file says AI was used to make or change it.",
        "part": "This file says part of it was made with AI.",
        "": "This file has a possible link to an AI tool.",
    }[use]
    short = {"made": "Says it was made with AI", "used": "Says AI was used",
             "part": "Says part was made with AI", "": "Possible link to an AI tool"}[use]
    return Summary(headline, f"{sentence} {caution}", short + (f" · {name}" if name else ""))


def _details_summary(data):
    camera, software, taken = camera_name(data), software_name(data), taken_on(data)
    if camera:
        parts = []
        if taken:
            parts.append(f"The date inside is {taken}.")
        if software:
            parts.append(f"It also names {software}, so the picture may have been edited.")
        return Summary(f"This file names a camera: {camera}.",
                       " ".join([*parts, "These details can be changed."]), f"Names a camera · {camera}")
    if software:
        return Summary(f"This file names an app: {software}.",
                       "That app may have made, edited or only saved the picture. These details can be changed.",
                       f"Names an app · {software}")
    return None


def summarize(rows, *, crop=False, first_seen=None):
    """The answer at the top of a report. ``rows`` maps slugs to check rows."""
    data = {slug: (row.get("data") or {}) for slug, row in rows.items()}
    status = {slug: row["status"] for slug, row in rows.items()}
    found = []  # (slug, summary), strongest first

    if status.get("c2pa") == "FOUND":
        found.append(("c2pa", _c2pa_summary(data["c2pa"])))
    if ai_details := _ai_details_summary(data.get("exif", {})):
        found.append(("exif", ai_details))
    if status.get("invisible") == "FOUND":
        name, generator = _watermark(data["invisible"])
        found.append(("invisible", Summary(
            f"This image carries a hidden watermark used by {name}." if generator
            else f"This image carries a hidden watermark: {name}.",
            "That's an AI image generator." if generator
            else "It points to a record. It doesn't say how the image was made.",
            f"Hidden watermark · {name}",
        )))
    automated = data.get("synthid", {}).get("automated") or {}
    if automated.get("detected") and automated.get("source") == "this image":
        found.append(("synthid", Summary(
            "OpenAI recognized this image as one of its own.",
            "Its automatic checker found OpenAI's marks in the image.", "Recognized by OpenAI",
        )))
    if not ai_details and (details := _details_summary(data.get("exif", {}))):
        found.append(("exif", details))
    # A plain signature with no story yields to a file that says AI was used.
    if len(found) > 1 and found[0][0] == "c2pa" and found[0][1].short.startswith("Signed record ·") and ai_details:
        found[0], found[1] = found[1], found[0]

    if found:
        slug, lead = found[0]
        also = [describe(rows[other]).message for other, _ in found[1:3] if other != slug and other in rows]
        return Summary(lead.headline, lead.detail, lead.short, True, also)

    if status.get("c2pa") == "REFERENCED":
        return Summary("This file points to a signed record we couldn't read.",
                       describe(rows["c2pa"]).explanation, "Links to a signed record")
    if status.get("c2pa") == "SIMILAR":
        matches = data["c2pa"].get("matches") or [{}]
        copy = next((m for m in matches if m.get("is_self_match")), None)
        signer, ai = _signed_fact((copy or matches[0]).get("fact_data"))
        kind = "matching copy" if copy else "similar image"
        names = f"The record on that {'copy' if copy else 'image'} names {signer}" if signer else "It has a signed record"
        return Summary(f"This {'crop' if crop else 'file'} has no record, but a {kind} does.",
                       names + (" and says AI was involved" if ai else "") + ". That record belongs to the other file.",
                       f"A {kind} has a signed record")

    unfinished = [slug for slug in FILE_CHECKS if status.get(slug) in {"ERROR", "NOT_RUN"}]
    seen = f" We first saw this picture on {day(first_seen)}." if day(first_seen) else ""
    if unfinished:
        return Summary("We found no clues, but a check didn't finish.",
                       "Open the check below to try it again." + seen, "A check didn't finish", False)
    if crop:
        return Summary("We found no clues in this crop.",
                       "A crop is a new file, so any record in the original stays with the original." + seen,
                       "No clues found", False)
    return Summary("We found no clues in this file.",
                   "That's common. It doesn't tell you whether the picture is real or made with AI." + seen,
                   "No clues found", False)
