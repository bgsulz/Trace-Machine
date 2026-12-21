"""Read camera, app and AI tool details the way a person would say them."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

# What each kind of finding from the metadata analyzer means. ``use`` is what
# the file itself claims: AI "made" the image, was "used" on it, or "" when
# the detail only hints at a tool.
_TOOLS: dict[str, tuple[str, str, str]] = {
    "ComfyUI": ("ComfyUI", "an app for making images with AI", "settings"),
    "Automatic1111": ("Stable Diffusion", "an AI image generator", "settings"),
    "xAI/Grok signature": ("Grok", "an AI tool that makes images", "settings"),
    "Samsung Galaxy AI marker": ("Samsung Galaxy AI", "a set of AI photo editing tools", "used"),
    "HuggingFace job marker": ("Hugging Face", "a site that hosts AI tools", ""),
}
# Names that can appear inside a "software" or "credit" field.
_NAMED_TOOLS = (
    ("adobe firefly", "Adobe Firefly"), ("firefly", "Adobe Firefly"),
    ("dall-e", "DALL-E"), ("dall e", "DALL-E"), ("dalle", "DALL-E"), ("dall·e", "DALL-E"),
    ("midjourney", "Midjourney"), ("stable diffusion", "Stable Diffusion"),
    ("stable-diffusion", "Stable Diffusion"), ("sdxl", "Stable Diffusion XL"),
    ("comfyui", "ComfyUI"), ("automatic1111", "Automatic1111"), ("invokeai", "InvokeAI"),
    ("gpt-image", "OpenAI’s image model"), ("chatgpt", "ChatGPT"), ("ideogram", "Ideogram"),
    ("leonardo", "Leonardo"), ("nano banana", "Google Gemini"), ("gemini", "Google Gemini"),
    ("imagen", "Google Imagen"), ("flux", "FLUX"), ("grok", "Grok"), ("recraft", "Recraft"),
    ("novelai", "NovelAI"), ("nightcafe", "NightCafe"), ("craiyon", "Craiyon"),
)


def tool_claim(finding: dict[str, Any]) -> tuple[str, str, str]:
    """``(use, name, sentence)`` for one AI finding in a file's details.

    ``use`` is "settings" (contains a generator's settings), "made", "used",
    "part", or "" when it's only a hint.
    """
    tool = str(finding.get("tool") or "")
    value = str((finding.get("metadata") or {}).get("value") or finding.get("full_text") or "")
    if tool in _TOOLS:
        name, what, use = _TOOLS[tool]
        if use == "settings":
            return use, name, f"It contains settings from {name}, {what}."
        if use == "used":
            return use, name, f"It has a mark left by {name}, {what}."
        return use, name, f"It has a job number from {name}, {what}."
    if tool == "IPTC AI source":
        if value.startswith("composite"):
            return "part", "", "A label inside says part of the image was made with AI."
        if value == "algorithmicMedia":
            return "", "", "A label inside says software drew this image."
        return "made", "", "A label inside says the image was made with AI."
    if tool == "IPTC AI disclosure":
        named = "" if value == "fields present" else value
        return "used", named, (
            f"A label inside names the AI system {named}." if named
            else "A label inside mentions an AI system."
        )
    if tool.startswith("China AIGC"):
        return "made", "", "It carries the label China requires on AI-made images."
    if tool == "Embedded AI metadata":
        return "settings", "", "It contains settings saved by an AI image tool."
    normalized = value.lower().replace("_", " ")
    named = next((label for token, label in _NAMED_TOOLS if token in normalized), "")
    if named:
        return "settings", named, f"It names {named}, an AI image tool."
    shown = value if len(value) <= 80 else value[:77].rstrip() + "…"
    return "settings", "", f"A note inside says “{shown}”."


def prompt_text(findings: list[dict[str, Any]]) -> str:
    """The words someone typed to generate the image, if the file kept them."""
    for finding in findings:
        metadata = finding.get("metadata") or {}
        if text := metadata.get("prompt"):
            return str(text).strip()
        parsed = metadata.get("parsed_json")
        if parsed and (text := _comfy_prompt(parsed)):
            return text
        if finding.get("tool") == "Embedded AI metadata" and str(finding.get("key", "")).lower() in (
            "prompt", "sd:prompt", "dream"
        ):
            return str(finding.get("full_text") or "").strip()
    return ""


def _comfy_prompt(graph: Any) -> str:
    """Follow a ComfyUI sampler's "positive" input back to its text."""
    if not isinstance(graph, dict):
        return ""
    nodes = {str(key): node for key, node in graph.items() if isinstance(node, dict) and "class_type" in node}

    def text_from(link: Any, depth: int = 0) -> str:
        if isinstance(link, str):
            return link.strip()
        if depth > 6 or not isinstance(link, list) or not link:
            return ""
        inputs = (nodes.get(str(link[0])) or {}).get("inputs")
        if not isinstance(inputs, dict):
            return ""
        for key in ("text", "text_g", "prompt", "string", "value", "positive", "conditioning", "t5xxl"):
            if text := text_from(inputs.get(key), depth + 1):
                return text
        return ""

    for node in nodes.values():
        inputs = node.get("inputs")
        if isinstance(inputs, dict) and isinstance(inputs.get("positive"), list):
            if text := text_from(inputs["positive"]):
                return text
    return ""


def _fields(data: dict[str, Any]) -> dict[str, str]:
    return {item["label"]: str(item["value"]).strip() for item in data.get("friendly_summary") or []}


def camera_name(data: dict[str, Any]) -> str:
    fields = _fields(data)
    make, model = fields.get("Camera make", ""), fields.get("Camera model", "")
    if not model:
        return make.title() if make.isupper() and len(make) > 3 else make
    if not make or model.lower().startswith(make.lower().split()[0]):
        return model
    return f"{make.title() if make.isupper() and len(make) > 3 else make} {model}"


def software_name(data: dict[str, Any]) -> str:
    """The editing app, skipping phone firmware like "17.1" or "S918BXXU3"."""
    fields = _fields(data)
    for label in ("Software", "Creator tool"):
        value = fields.get(label, "")
        if "firmware" in value.lower():
            continue
        if re.search(r"[A-Za-z][a-z]{2,}", value) or value.startswith("GIMP"):
            return value if len(value) <= 60 else value[:57].rstrip() + "…"
    return ""


def taken_on(data: dict[str, Any]) -> str:
    return day(_fields(data).get("Date taken"))


def day(value: Any) -> str:
    """"Nov 3, 2026" from an EXIF or ISO date. Empty if it isn't one."""
    match = re.match(r"(\d{4})[:-](\d{2})[:-](\d{2})", str(value or ""))
    if not match:
        return ""
    try:
        date = datetime(*map(int, match.groups()))
    except ValueError:
        return ""
    return f"{date:%b} {date.day}, {date.year}"
