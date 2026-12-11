"""The agent skill file (SKILL.md) and its entry for the MCP Skills extension (design 20.7)."""

from __future__ import annotations

import hashlib
from importlib import resources
from pathlib import Path

from . import frontmatter

SKILL_NAME = "tackdown"
SKILL_URI = f"skill://{SKILL_NAME}/SKILL.md"
SKILL_MIME_TYPE = "text/markdown"


def skill_bytes() -> bytes:
    """The bytes of SKILL.md: the packaged copy, else the repository file of a source checkout.
    Raises OSError when neither can be read."""
    try:
        return resources.files("tackdown").joinpath("SKILL.md").read_bytes()
    except OSError:
        return (Path(__file__).resolve().parents[2] / "skills" / "tackdown" / "SKILL.md").read_bytes()


def skill_entry(data: bytes) -> dict:
    """The `Skill` entry for SKILL.md with content `data`: its URI, its front matter as written and
    the complete file list (SKILL.md alone) with the digest and size of exactly these bytes."""
    meta, _ = frontmatter.parse(data.decode("utf-8"), "SKILL.md")
    if meta.get("name") != SKILL_NAME or not isinstance(meta.get("description"), str) or not meta["description"]:
        raise ValueError(f"SKILL.md front matter must have name {SKILL_NAME} and a description")
    return {
        "uri": SKILL_URI,
        "frontmatter": dict(meta),
        "resources": [{"uri": SKILL_URI, "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                       "size": len(data)}],
    }
