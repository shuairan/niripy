"""Differences between the niri versions that niripy supports.

niripy supports niri 25.11 and newer. The tables list what changed since then;
`tests/test_compat.py` checks them against niri's own IPC definition.
"""

import re
from typing import Any, NamedTuple

_UNCHANGED = {"AdjustFixed": 0.0}

ACTION_DEFAULTS: dict[str, dict[str, Any]] = {
    "quit": {"skip_confirmation": False},
    "screenshot": {"show_pointer": True},
    "screenshot-screen": {"write_to_disk": True, "show_pointer": True},
    "screenshot-window": {"write_to_disk": True, "show_pointer": False},
    "move-window-to-workspace-down": {"focus": True},
    "move-window-to-workspace-up": {"focus": True},
    "move-window-to-workspace": {"focus": True},
    "move-column-to-workspace-down": {"focus": True},
    "move-column-to-workspace-up": {"focus": True},
    "move-column-to-workspace": {"focus": True},
    "move-floating-window": {"x": _UNCHANGED, "y": _UNCHANGED},
}
"""Parameters that niri before 26.12 requires, with the defaults of niri 26.12."""

ACTION_SINCE: dict[str, tuple[int, ...]] = {
    "stop-cast": (26, 4),
    "change-vt": (26, 12),
    "focus-panel-next": (26, 12),
    "focus-panel-previous": (26, 12),
    "force-send-frame-callbacks": (26, 12),
    "move-column-to-new-workspace-above": (26, 12),
    "move-column-to-new-workspace-below": (26, 12),
    "move-window-to-new-workspace-above": (26, 12),
    "move-window-to-new-workspace-below": (26, 12),
    "set-window-fullscreen": (26, 12),
    "set-window-maximized-to-edges": (26, 12),
    "set-windowed-fullscreen": (26, 12),
    "toggle-touchpad": (26, 12),
    "unset-window-fullscreen": (26, 12),
    "unset-window-maximized-to-edges": (26, 12),
    "unset-windowed-fullscreen": (26, 12),
}
"""The niri release that added an action, for actions newer than niri 25.11."""

PARAM_SINCE: dict[str, dict[str, tuple[int, ...]]] = {
    "load-config-file": {"path": (26, 4)},
    "screenshot": {"send_notification": (26, 12)},
    "screenshot-screen": {"send_notification": (26, 12)},
    "screenshot-window": {"show_pointer": (26, 4), "send_notification": (26, 12)},
    "focus-window-previous": {"scope": (26, 12), "filter": (26, 12)},
    "move-column-left": {"focus": (26, 12)},
    "move-column-right": {"focus": (26, 12)},
    "move-column-to-first": {"focus": (26, 12)},
    "move-column-to-last": {"focus": (26, 12)},
    "move-column-to-index": {"focus": (26, 12)},
    "move-window-down": {"focus": (26, 12)},
    "move-window-up": {"focus": (26, 12)},
    "swap-window-left": {"focus": (26, 12)},
    "swap-window-right": {"focus": (26, 12)},
    "focus-workspace": {"skip_animation": (26, 12)},
    "focus-workspace-down": {"skip_animation": (26, 12)},
    "focus-workspace-up": {"skip_animation": (26, 12)},
    "focus-workspace-previous": {"skip_animation": (26, 12)},
}
"""The niri release that added a parameter to an already existing action."""


class NiriVersion(NamedTuple):
    """A parsed niri version."""

    release: tuple[int, ...]
    """The release, e.g. `(26, 12)`. For a git build, the release it is based on."""
    is_git_build: bool
    """Whether niri was built from commits after the release."""

    @classmethod
    def parse(cls, text: str) -> "NiriVersion | None":
        """Parse niri's version string, e.g. `26.04 (v26.04-398-gd6754e6ce)`.

        Returns:
            The parsed version, or None if the text is not a niri version.
        """
        match = re.match(r"\d+(?:\.\d+)+", text)
        if match is None:
            return None
        release = tuple(int(part) for part in match[0].split("."))
        return cls(release, re.search(r"-\d+-g[0-9a-f]+", text) is not None)

    def includes(self, since: tuple[int, ...]) -> bool | None:
        """Whether this version has a feature that was added in the given release.

        Returns:
            None if that is unknown, because a git build may already contain
                features of the next release.
        """
        if self.release >= since:
            return True
        return None if self.is_git_build else False

    def may_be_newer_than(self, release: tuple[int, ...]) -> bool:
        """Whether this version can have features that the given release lacks."""
        base = self.release[: len(release)]
        return base > release or (base == release and self.is_git_build)


def required_release(action: str, param: str | None = None) -> tuple[int, ...] | None:
    """The release that an action or its parameter needs, None if niri 25.11 is enough."""
    since = ACTION_SINCE.get(action)
    if since is None and param is not None:
        since = PARAM_SINCE.get(action, {}).get(param)
    return since


def format_release(release: tuple[int, ...]) -> str:
    """Format a release the way niri does, e.g. `(26, 4)` as `26.04`."""
    major, minor, *patch = release
    return ".".join([str(major), f"{minor:02}", *map(str, patch)])
