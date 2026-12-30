"""Extract the parts of niri's IPC definition that niripy is tested against.

Run this for every new niri release, then run the tests. They fail for everything
that niripy does not know yet:

    python scripts/extract_ipc_schema.py ~/src/niri v26.12
"""

import argparse
import json
import re
import subprocess
from pathlib import Path

OUTPUT_DIR = Path(__file__).parent.parent / "tests" / "ipc_schema"
ENUMS_WITH_FIELDS = ("Action", "Event")
PLAIN_ENUMS = ("Request", "CastKind")
STRUCTS = (
    "Window",
    "WindowLayout",
    "Workspace",
    "Output",
    "LogicalOutput",
    "Mode",
    "Cast",
    "LayerSurface",
    "Overview",
    "KeyboardLayouts",
    "Timestamp",
)


def _body(source: str, kind: str, name: str) -> str | None:
    match = re.search(rf"^pub {kind} {name} \{{\n(.*?)^\}}", source, re.S | re.M)
    return match[1] if match else None


def _fields(body: str, indent: int) -> dict[str, dict[str, str | bool]]:
    """Map each field to its Rust type and whether niri rejects a request without it."""
    fields: dict[str, dict[str, str | bool]] = {}
    has_default = False
    for line in body.splitlines():
        if re.match(r"\s*#\[serde\(default", line):
            has_default = True
        match = re.match(rf" {{{indent}}}(?:pub )?(\w+): (.+),$", line)
        if match:
            optional = has_default or match[2].startswith("Option<")
            fields[match[1]] = {"type": match[2], "required": not optional}
            has_default = False
    return fields


def _variants(body: str) -> dict[str, str]:
    """Map each enum variant to the source text up to the next variant."""
    parts = re.split(r"^    ([A-Z]\w*)", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def extract(source: str) -> dict[str, object]:
    schema: dict[str, object] = {}
    for name in ENUMS_WITH_FIELDS:
        variants = _variants(_body(source, "enum", name) or "")
        schema[name] = {v: _fields(text, 8) for v, text in variants.items()}
    for name in PLAIN_ENUMS:
        schema[name] = list(_variants(_body(source, "enum", name) or ""))
    structs = {name: _body(source, "struct", name) for name in STRUCTS}
    schema["structs"] = {
        name: list(_fields(body, 4)) for name, body in structs.items() if body
    }
    return schema


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("niri_repo", type=Path, help="path to a niri git checkout")
    parser.add_argument("tag", help="release tag, e.g. v26.12")
    args = parser.parse_args()

    source = subprocess.run(
        ["git", "-C", args.niri_repo, "show", f"{args.tag}:niri-ipc/src/lib.rs"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    schema = extract(source)
    if not schema["Action"] or not schema["Event"]:
        raise SystemExit("No actions or events found, niri's source layout has changed")

    path = OUTPUT_DIR / f"{args.tag.removeprefix('v')}.json"
    path.write_text(json.dumps(schema, indent=1) + "\n")
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
