"""Translate individual checks into attributed findings without scoring an image."""

from dataclasses import dataclass

from .ui import status_ui


@dataclass(frozen=True)
class Finding:
    title: str
    message: str
    explanation: str = ""
    state: str = "found"


def describe(row):
    slug, status, data = row["slug"], row["status"], row["data"]
    title = {
        "c2pa": "Editing history",
        "exif": "File information",
        "invisible": "Hidden watermarks",
        "human": "Community opinions",
        "synthid": "Checks by AI providers",
    }.get(slug, row["name"])
    state = status_ui(status, slug)["state"]
    if status in {"NOT_RUN", "UNKNOWN", "LOADING"}:
        return Finding(title, "No result is available yet.", state="off")
    if state in {"error", "off"}:
        return Finding(title, "This check failed." if state == "error" else
                       "This check is unavailable.", state=state)

    if slug == "c2pa":
        if status == "REFERENCED":
            return Finding(title, "This file links to an editing record.",
                           "Private checks skip links inside the file." if (row.get("context") or {}).get("private")
                           else "We couldn't read the linked record.", "action")
        if status == "SIMILAR":
            return Finding(title, "A similar image has a signed record.",
                           "That record belongs to another file. See Similar images below.", "related")
        if status == "FOUND":
            signer = data.get("signer")
            origins = data.get("origin_signals") or []
            message = "The file contains a signed record."
            if signer and signer.lower() != "unknown":
                message = f"The record names {signer} as the signer."
            notes = []
            if "ai" in origins:
                notes.append("The record mentions AI generation.")
            if "camera" in origins:
                notes.append("The record mentions camera capture.")
            trust = data.get("trust_assessment") or {}
            if data.get("signature_status") == "invalid":
                notes.insert(0, "The signature failed verification.")
            elif trust.get("durability") == "expired_no_tsa":
                notes.insert(0, "We can't confirm the signer. The certificate expired and the signing date is unverified.")
            elif trust.get("durability") == "revoked":
                notes.insert(0, "The signing certificate was revoked.")
            elif trust.get("overall_severity") != "good" or data.get("signature_status") != "valid":
                notes.insert(0, "We couldn't fully verify the record.")
            else:
                notes.append("A signature identifies who signed the record. It can't confirm what happened in the scene.")
            return Finding(title, message, " ".join(notes))
        return Finding(title, "No signed editing history found.",
                       "Taking a screenshot or saving a new copy can remove this history.", "none")

    if slug == "exif":
        tools = list(dict.fromkeys(f["tool"] for f in data.get("findings", []) if f.get("tool")))
        fields = [item for item in data.get("friendly_summary", [])
                  if item["label"] not in {"Dimensions", "File type", "Color mode"}]
        if tools:
            return Finding(title, f"The file contains settings associated with {', '.join(tools)}.",
                           "People and apps can change or remove these details.")
        if fields:
            return Finding(title, f'{fields[0]["label"]} · {fields[0]["value"]}',
                           "These details are saved by the camera or app and can be changed.")
        if status == "FOUND":
            return Finding(title, "The file contains information associated with an AI tool.")
        return Finding(title, "No familiar AI tool settings found.",
                       "Many tools leave no identifying details in the file.", "none")

    if slug == "invisible":
        if status == "FOUND":
            labels = [f["label"] for f in data.get("findings", []) if f.get("label")]
            return Finding(title, "Hidden watermark found" + (" · " + ", ".join(labels) if labels else ""))
        return Finding(title, "No recognized watermark found.",
                       "This check can read only a few kinds of watermark.", "none")

    if slug == "human":
        count = (data.get("totals") or {}).get("total_votes", 0)
        message = f"{count} vote{'s' if count != 1 else ''}." if count else "No votes yet."
        return Finding(title, message, "These are people's opinions about this image and close copies.", "opinion")

    if slug == "synthid":
        if status == "MANUAL" and not data.get("automated"):
            return Finding(title, "Not checked yet. Open a provider’s checker.", state="action")
        if data.get("contested"):
            return Finding(title, "People reported conflicting results.", state="related")
        if status == "CHECKED" and not data.get("automated"):
            return Finding(title, "People reported no matches from the checkers.", state="related")
    return Finding(title, row.get("summary", ""), state=state)
