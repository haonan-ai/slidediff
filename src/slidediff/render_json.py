"""Machine-readable JSON renderer for CI pipelines and AI agents."""

from __future__ import annotations

import json
from typing import Any

from slidediff import __version__
from slidediff.models import DeckDiff


def deck_diff_to_json_dict(deck_diff: DeckDiff, *, include_images: bool = False) -> dict[str, Any]:
    """Convert DeckDiff into a versioned JSON-serializable dictionary."""
    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "tool": "slidediff",
        "version": __version__,
        **deck_diff.to_dict(),
    }
    if not include_images:
        for slide in payload.get("slides", []):
            vis = slide.get("visual")
            if isinstance(vis, dict):
                vis.pop("old_image_b64", None)
                vis.pop("new_image_b64", None)
                vis.pop("diff_image_b64", None)
    return payload


def render_json(deck_diff: DeckDiff, *, include_images: bool = False, indent: int = 2) -> str:
    """Serialize DeckDiff as formatted JSON."""
    return json.dumps(
        deck_diff_to_json_dict(deck_diff, include_images=include_images),
        ensure_ascii=False,
        indent=indent,
    )
