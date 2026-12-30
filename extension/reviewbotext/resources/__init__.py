"""API resources for the Review Bot extension.

Version Changed:
    5.0:
    Resources now live in sub-modules. This provides forwarding imports.
"""

from __future__ import annotations

from reviewbotext.resources.review import review_bot_review_resource
from reviewbotext.resources.tool import tool_resource


__all__ = (
    'review_bot_review_resource',
    'tool_resource',
)
