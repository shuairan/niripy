"""Tests for the support of several niri versions.

The files in ipc_schema/ are extracted from niri's own IPC definition, see
scripts/extract_ipc_schema.py.
"""

import json
import logging
from pathlib import Path
from typing import get_args

import pytest

from niripy import models
from niripy.action_params import ACTION_PARAMS, NEWEST_RELEASE
from niripy.compat import (
    ACTION_DEFAULTS,
    ACTION_SINCE,
    PARAM_SINCE,
    NiriVersion,
)
from niripy.events import NiriEvent
from niripy.instances import ActionCmd, Instance, RequestCmd, _kebab_to_pascal

SCHEMAS = {
    path.stem: json.loads(path.read_text())
    for path in sorted((Path(__file__).parent / "ipc_schema").glob("*.json"))
}
OLDEST, *NEWER = SCHEMAS
LATEST = list(SCHEMAS)[-1]
RELEASE = {
    "25.11": "25.11 (b35bcae)",
    "26.04": "26.04 (8ed0da4)",
    "26.12": "26.12 (v26.12)",
}
GIT_BUILD = "26.04 (v26.04-398-gd6754e6ce)"
# Requests with their own API or without a use in the library.
UNSUPPORTED_REQUESTS = {"Action", "EventStream", "Output", "ReturnError"}


def as_version(text: str) -> tuple[int, int]:
    major, minor = text.split(".")
    return int(major), int(minor)


class FakeSocket:
    """Answers like niri and records the actions it receives."""

    path = "/tmp/niri.sock"

    def __init__(self, version: str):
        self.version = version
        self.actions: list[dict] = []

    def send_command(self, message):
        if message == "Version":
            return json.dumps({"Ok": {"Version": self.version}})
        self.actions.append(message["Action"])
        return '{"Ok":"Handled"}'


@pytest.fixture
def connect(monkeypatch):
    def _connect(version: str) -> Instance:
        monkeypatch.setattr("niripy.instances.Socket", lambda: FakeSocket(version))
        return Instance()

    return _connect


class TestNiriVersion:
    @pytest.mark.parametrize(
        ("text", "release", "is_git_build"),
        [
            ("25.11 (b35bcae)", (25, 11), False),
            ("26.12 (v26.12)", (26, 12), False),
            ("25.05.1 (unknown commit)", (25, 5, 1), False),
            (GIT_BUILD, (26, 4), True),
        ],
    )
    def test_parse(self, text, release, is_git_build):
        assert NiriVersion.parse(text) == NiriVersion(release, is_git_build)

    def test_parse_unknown_version(self):
        assert NiriVersion.parse("unknown") is None


class TestTablesMatchNiri:
    def test_actions_are_complete(self):
        known = {_kebab_to_pascal(a) for a in get_args(ActionCmd)}
        assert known == set(SCHEMAS[LATEST]["Action"])

    def test_events_are_complete(self):
        known = {c.__name__ for c in NiriEvent.__subclasses__()}
        assert known == set(SCHEMAS[LATEST]["Event"])

    def test_requests_are_complete(self):
        known = {_kebab_to_pascal(r) for r in get_args(RequestCmd)}
        assert set(SCHEMAS[LATEST]["Request"]) - known == UNSUPPORTED_REQUESTS

    def test_cast_kinds_are_complete(self):
        assert set(models.CastKind) == set(SCHEMAS[LATEST]["CastKind"])

    def test_action_since(self):
        expected = {}
        known = set(SCHEMAS[OLDEST]["Action"])
        for version in NEWER:
            new = set(SCHEMAS[version]["Action"]) - known
            expected |= {action: as_version(version) for action in new}
            known |= new
        assert {_kebab_to_pascal(a): v for a, v in ACTION_SINCE.items()} == expected

    def test_param_since(self):
        expected = {}
        known = dict(SCHEMAS[OLDEST]["Action"])
        for version in NEWER:
            for action, params in SCHEMAS[version]["Action"].items():
                for param in set(params) - set(known.get(action, params)):
                    expected[action, param] = as_version(version)
            known |= SCHEMAS[version]["Action"]
        actual = {
            (_kebab_to_pascal(action), param): version
            for action, params in PARAM_SINCE.items()
            for param, version in params.items()
        }
        assert actual == expected

    def test_action_params(self):
        expected = {
            action: {param: info["required"] for param, info in params.items()}
            for action, params in SCHEMAS[LATEST]["Action"].items()
        }
        actual = {
            _kebab_to_pascal(action): {
                param.removesuffix("?"): not param.endswith("?") for param in params
            }
            for action, params in ACTION_PARAMS.items()
        }
        assert actual == expected

    def test_newest_release(self):
        assert NEWEST_RELEASE == as_version(LATEST)

    def test_defaults_cover_what_newer_niri_made_optional(self):
        expected = {
            (action, param)
            for schema in SCHEMAS.values()
            for action, params in schema["Action"].items()
            for param, info in params.items()
            if info["required"]
            and not SCHEMAS[LATEST]["Action"][action][param]["required"]
        }
        actual = {
            (_kebab_to_pascal(action), param)
            for action, params in ACTION_DEFAULTS.items()
            for param in params
        }
        assert actual == expected

    @pytest.mark.parametrize("version", SCHEMAS)
    def test_models_accept_the_fields_of_each_version(self, version):
        for name, fields in SCHEMAS[version]["structs"].items():
            model_fields = getattr(models, name).model_fields
            known = {info.alias or field for field, info in model_fields.items()}
            required = {
                info.alias or field
                for field, info in model_fields.items()
                if info.is_required()
            }
            assert required <= set(fields) <= known, name


class TestDefaults:
    def test_missing_param_is_filled_in(self, connect):
        niri = connect(RELEASE["26.04"])
        niri.action("move-window-to-workspace", reference={"Index": 2})
        assert niri.socket.actions == [
            {"MoveWindowToWorkspace": {"focus": True, "reference": {"Index": 2}}}
        ]

    def test_given_param_wins(self, connect):
        niri = connect(RELEASE["26.04"])
        niri.action("move-window-to-workspace-down", focus=False)
        assert niri.socket.actions == [{"MoveWindowToWorkspaceDown": {"focus": False}}]

    def test_calls_do_not_share_defaults(self, connect):
        niri = connect(RELEASE["26.04"])
        niri.action("move-floating-window", x={"SetFixed": 5})
        niri.action("move-floating-window")
        unchanged = {"AdjustFixed": 0.0}
        assert niri.socket.actions[1] == {
            "MoveFloatingWindow": {"x": unchanged, "y": unchanged}
        }


class TestSupports:
    @pytest.mark.parametrize(
        ("version", "action", "param", "expected"),
        [
            (RELEASE["26.04"], "set-window-fullscreen", None, False),
            (RELEASE["26.12"], "set-window-fullscreen", None, True),
            (RELEASE["25.11"], "stop-cast", None, False),
            (RELEASE["26.04"], "stop-cast", None, True),
            (RELEASE["26.04"], "move-column-left", None, True),
            (RELEASE["26.04"], "move-column-left", "focus", False),
            (RELEASE["26.12"], "move-column-left", "focus", True),
            (RELEASE["26.04"], "set-window-fullscreen", "id", False),
            # A git build may or may not contain what came after its last release.
            (GIT_BUILD, "set-window-fullscreen", None, None),
            (GIT_BUILD, "stop-cast", None, True),
            ("unknown", "set-window-fullscreen", None, None),
            ("unknown", "close-window", None, True),
        ],
    )
    def test_supports(self, connect, version, action, param, expected):
        assert connect(version).supports(action, param) is expected


class TestWarnings:
    def warnings(self, caplog):
        return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]

    def test_ignored_param(self, connect, caplog):
        niri = connect(RELEASE["26.04"])
        niri.action("move-column-left", focus=False)
        assert self.warnings(caplog) == [
            "niri 26.04 ignores 'focus' of action 'move-column-left', it needs niri 26.12"
        ]
        assert niri.socket.actions == [{"MoveColumnLeft": {"focus": False}}]

    def test_unknown_action_is_still_sent(self, connect, caplog):
        niri = connect(RELEASE["26.04"])
        niri.action("set-window-fullscreen", id=1)
        assert self.warnings(caplog) == [
            "niri 26.04 does not know action 'set-window-fullscreen', it needs niri 26.12"
        ]
        assert niri.socket.actions == [{"SetWindowFullscreen": {"id": 1}}]

    def test_no_warning_for_filled_in_param(self, connect, caplog):
        connect(RELEASE["25.11"]).action("screenshot-window")
        assert self.warnings(caplog) == []

    @pytest.mark.parametrize("version", [RELEASE["26.12"], GIT_BUILD, "unknown"])
    def test_no_warning_without_a_known_problem(self, connect, caplog, version):
        connect(version).action("move-column-left", focus=False)
        assert self.warnings(caplog) == []


class TestParamChecks:
    def test_unknown_param_is_rejected(self, connect):
        niri = connect(RELEASE["26.12"])
        with pytest.raises(TypeError) as error:
            niri.action("move-column-left", foucs=False)
        assert str(error.value) == (
            "Action 'move-column-left' has no parameter 'foucs', known are: focus"
        )
        assert niri.socket.actions == []

    def test_param_of_action_without_params_is_rejected(self, connect):
        with pytest.raises(TypeError, match="known are: none"):
            connect(RELEASE["26.12"]).action("toggle-overview", id=1)

    def test_missing_params_are_rejected(self, connect):
        niri = connect(RELEASE["26.12"])
        with pytest.raises(TypeError) as error:
            niri.action("set-window-width", id=1)
        assert str(error.value) == "Action 'set-window-width' needs 'change'"
        assert niri.socket.actions == []

    def test_optional_params_can_be_left_out(self, connect):
        niri = connect(RELEASE["26.12"])
        niri.action("close-window")
        assert niri.socket.actions == [{"CloseWindow": {}}]

    @pytest.mark.parametrize(
        "version", ["27.05 (v27.05)", "26.12 (v26.12-20-gabcdef0)"]
    )
    def test_newer_niri_may_have_params_unknown_to_niripy(
        self, connect, caplog, version
    ):
        niri = connect(version)
        niri.action("close-window", force=True)
        assert niri.socket.actions == [{"CloseWindow": {"force": True}}]
        assert "has no parameter 'force'" in caplog.text
