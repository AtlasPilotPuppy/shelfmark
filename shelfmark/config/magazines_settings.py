"""Magazines (Pressarr) settings tab."""

from typing import Any

from shelfmark.core.logger import setup_logger
from shelfmark.core.settings_registry import (
    ActionButton,
    HeadingField,
    SettingsField,
    TextField,
    register_settings,
)

logger = setup_logger(__name__)


def _test_pressarr_connection(current_values: dict[str, Any] | None = None) -> dict[str, Any]:
    from shelfmark.pressarr.client import PressarrClient, PressarrError, configured_url

    url = configured_url((current_values or {}).get("PRESSARR_URL"))
    if not url:
        return {"success": False, "message": "Enter a valid Pressarr URL first"}
    try:
        PressarrClient(url).status()
    except PressarrError as exc:
        logger.warning("Pressarr connection test failed: %s", exc)
        return {"success": False, "message": "Could not reach Pressarr; see the log."}
    return {"success": True, "message": "Connected to Pressarr"}


@register_settings("magazines", "Magazines", icon="book", order=9)
def magazines_settings() -> list[SettingsField]:
    """Configure the Magazines page."""
    return [
        HeadingField(
            key="magazines_heading",
            title="Magazines (Pressarr)",
            description=(
                "Browse the magazines Pressarr tracks, search for issues and download them. "
                "Pressarr does the downloading."
            ),
        ),
        TextField(
            key="PRESSARR_URL",
            label="Pressarr URL",
            description="Leave empty to hide the Magazines page.",
            placeholder="http://pressarr:8585",
        ),
        ActionButton(
            key="test_pressarr",
            label="Test Connection",
            description="Check that Shelfmark can reach Pressarr",
            style="primary",
            callback=_test_pressarr_connection,
        ),
    ]
