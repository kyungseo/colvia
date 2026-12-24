"""Assemble an unsigned Preview ZIP from explicit, prepared release inputs."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


REQUIRED_PATHS = {"runtime", "verifier", "native_entry", "anchor"}
OPTIONAL_PATHS = {
    "notice_app", "windows_notice_entry", "windows_group_runner",
    "windows_group_runner_license", "windows_protected_mxc",
    "windows_protected_node", "windows_codex_archive",
    "macos_protected_node_archive",
    "windows_codex_verification_archive", "pdf_wheels",
}
REQUIRED_FIELDS = {
    "release", "sequence", "os_name", "architecture", "python_entry",
    "python_version", "sqlite_version", "configuration", "licenses",
}
OPTIONAL_FIELDS = {"document_assets"}


def read_inputs(path):
    inputs = json.loads(path.read_text(encoding="utf-8"))
    required = REQUIRED_PATHS | REQUIRED_FIELDS
    allowed = required | OPTIONAL_PATHS | OPTIONAL_FIELDS
    if not isinstance(inputs, dict) or not required <= inputs.keys() <= allowed:
        raise ValueError("expected the required release inputs and only documented optional inputs")

    def input_path(value):
        if not isinstance(value, str) or not value:
            raise ValueError("expected a nonempty input path")
        return (path.parent / value).absolute()

    for name in (REQUIRED_PATHS | OPTIONAL_PATHS) & inputs.keys():
        inputs[name] = input_path(inputs[name])
    if not isinstance(inputs["licenses"], dict):
        raise ValueError("expected a mapping from archive license member to input file")
    inputs["licenses"] = {
        member: input_path(value) for member, value in inputs["licenses"].items()
    }
    return inputs


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=(
            "The JSON object uses assemble() keyword names. Required fields: "
            + ", ".join(sorted(REQUIRED_PATHS | REQUIRED_FIELDS))
            + ". Optional fields: "
            + ", ".join(sorted(OPTIONAL_PATHS | OPTIONAL_FIELDS))
            + ". Relative input paths are relative to the JSON file. "
            "Mac ARM64 requires macos_protected_node_archive, the pinned official Node.js tar.gz. "
            "Installed guides are selected from the source checkout. "
            "No previous ZIP or signing material is read. See the Preview build guide "
            "in docs/development and the verifier lock under distribution for your platform."
        ),
    )
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source, output = args.source.absolute(), args.output.absolute()
    if output == source or source in output.parents:
        parser.error("output must be outside the source checkout")
    try:
        inputs = read_inputs(args.inputs.absolute())
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    sys.path[:0] = [str(source), str(source / "src")]
    from distribution.foundation_bundle import assemble, guide_sources

    node_archive = inputs.pop("macos_protected_node_archive", None)
    if inputs["os_name"] != "macos":
        if node_archive is not None:
            parser.error("macos_protected_node_archive applies to macOS ARM64")
        result = assemble(source=source, output=output, guides=guide_sources(source), **inputs)
    else:
        if node_archive is None:
            parser.error("macos_protected_node_archive is required for macOS ARM64")
        from distribution.macos import extract_protected_node
        from colvia.protected_tools import _mac_sign
        from colvia.release_protected_tools import _NODE

        with TemporaryDirectory(prefix=".colvia-node-", dir=output.parent) as temporary:
            checker = extract_protected_node(node_archive, Path(temporary) / "node")
            _mac_sign(checker["macos_protected_node"], _NODE)
            # Assembly verifies the signed image bytes and exact executable mode
            # in the emitted inventory, including a second check during ZIP write.
            result = assemble(source=source, output=output, guides=guide_sources(source),
                              **inputs, **checker)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
