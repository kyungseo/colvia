"""Opt-in, project-scoped status for a trusted local Mac Codex host."""

from contextlib import closing
import json
from pathlib import Path
import stat
import sys
import tomllib

from .codec import require
from . import knowledge_chat as chat
from .maps import command_map_reads
from .project_status import GROUPS, resume_status
from .project_setup import ProjectSetup
from .ui_language import ui_text

SERVER = "colvia_status"
NAME = "get_project_work_status"
TOOL = {
    "name": NAME,
    "description": (
        "Read this project's current Colvia Work counts and accepted revision numbers. "
        "For a status summary (작업 현황), call once per request, with no arguments."
    ),
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
}
INSTRUCTIONS = (
    "For this project's Colvia status summary, use get_project_work_status once instead of shell status. "
    "Follow project rules and host approvals. For another project switch chats. "
    "Report only page counts and anonymous revision numbers. Do not match rows across lists or infer "
    "titles, latest acceptance, file contents or working tree cleanliness. Previously accepted revisions "
    "do not imply acceptance of later edits. If partial, state the gap. On failure report unknown and stop. "
    "No retries, permission escalation, broader lookup, or changes."
)
INVALID = "status-registration-invalid"


def spec(entry, binding, launcher=None):
    if launcher is None:
        launcher, _ = ProjectSetup(entry.home)._entry()
    return {"command": str(launcher),
            "args": ["--management-root", str(entry.home.root), "project", "status-mcp", ":".join(binding)]}


def read(files, path):
    # Reject special files before opening them. The bounded reader also checks
    # ancestors, no-follow, link count and an unchanged file on the handle.
    try:
        require(stat.S_ISREG(path.lstat().st_mode), INVALID)
    except FileNotFoundError:
        pass
    return chat.read_configuration(files, path)


def section(command):
    return chat.codex_section(command, server=SERVER, tool=NAME)


def settings(previous, command, remove):
    try:
        text = (previous or b"").decode("utf-8")
        parsed = tomllib.loads(text)
        servers = parsed.setdefault("mcp_servers", {})
        require(isinstance(servers, dict), INVALID)
        desired = dict(command, enabled_tools=[NAME])
        current = servers.get(SERVER)
        newline = "\r\n" if "\r\n" in text else "\n"
        block = section(command).replace("\n", newline)
        if current == desired and not remove:
            return previous
        if SERVER in servers:
            # A restored project can have a different instance/workspace.
            # Keep the portal's exact installation and project boundary.
            require(current == desired or chat.same_project_registration(current, desired), INVALID)
            old = section(current).replace("\n", newline)
            require(text.count(old) == 1, INVALID)
            result = text.replace(old, "" if remove else block, 1)
        else:
            require(not remove, INVALID)
            result = text + (newline if text and not text.endswith("\n") else "") + block
        if remove:
            del servers[SERVER]
            if not servers and "mcp_servers" not in tomllib.loads(result):
                del parsed["mcp_servers"]
        else:
            servers[SERVER] = desired
        require(tomllib.loads(result) == parsed, INVALID)
        return result.encode("utf-8")
    except (ValueError, RecursionError):
        require(False, INVALID)


def register(entry, root, args):
    from .knowledge_chat import setup, ChatSetupBlocked

    remove = args.remove
    try:
        value = setup(entry, root, "codex", receipt=args.receipt,
                      status_action="remove" if remove else "register")
    except ChatSetupBlocked as exc:
        value = exc.report
    value.update(kind="project-status-setup", tool=NAME, action="remove" if remove else "register")
    warning = ui_text(
        "이 Mac의 현재 프로젝트에서 Codex가 작업 상태별 건수와 수락한 판 번호를 조회합니다. "
        "제목·본문은 보내지 않습니다. 포털과 별도이며 호스트의 승인 절차는 그대로입니다. "
        "설치 경로가 들어 있는 .codex/config.toml을 공유하지 마세요.",
        "In this project on this Mac, Codex can read Work counts by status and accepted revision numbers. "
        "No titles or content. Portal access is separate. Host approvals still apply. "
        "Keep .codex/config.toml private because it contains local installation paths.")
    state = value["state"]
    if state == "ready":
        prompt = ui_text("조회 연결을 해제하려면", "To disconnect status") if remove else ui_text(
            "조회 연결을 허용하려면", "To allow status lookup")
        cmd = "./colvia project status-setup" + (" --remove" if remove else "")
        message = warning + "\n" + prompt + ui_text(" 프로젝트 최상위 폴더에서 실행하세요.", ", run this at the project root.")
        value["command"] = cmd + " --receipt " + value["receipt"]
        message += "\n" + value["command"]
    elif state in ("blocked", "unconfirmed"):
        message = ui_text("조회 설정을 확인하지 못했습니다. .codex/config.toml의 colvia_status 항목을 확인하세요.",
                          "Status setup was not confirmed. Check colvia_status in .codex/config.toml.")
    elif remove:
        value["state"] = "removed"
        message = ui_text("상태 조회 연결을 해제했습니다.", "Status lookup disconnected.")
    else:
        message = warning + "\n" + ui_text("이 프로젝트에서 새 Codex 대화를 여세요.",
                                          "Start a new Codex chat in this project.")
    value["message"] = message
    print(json.dumps(value, ensure_ascii=False) if args.json else message)
    return 2 if state in ("blocked", "unconfirmed") else 0


def summary(result):
    def page(name, groups):
        source = result[name]
        counts = {key: 0 for key in groups}
        revisions = []
        for row in source["items"]:
            group = row["group"]
            counts[group] += 1
            if group in ("accepted", "previously-accepted"):
                fields = row if group == "accepted" else row["last_accepted"]
                revision = fields["revision"]
                require(type(revision) is int and revision > 0, "invalid-revision")
                revisions.append({"group": group, "revision": revision})
        return dict(counts=counts, partial=bool(source["partial"] or source["next"] or counts["unavailable"]),
                    **({"revisions": revisions} if name == "accepted" else {}))

    return {"current": page("current", GROUPS),
            "accepted": page("accepted", ("accepted", "previously-accepted", "unavailable"))}


class Status:
    def __init__(self, entry, binding):
        self.entry = entry
        self.root = Path.cwd()
        self.binding = binding

    def registered(self):
        require(self.root == Path.cwd() and self.entry.home.os_name == "macos", INVALID)
        raw = read(self.entry.home.files, self.root / chat.CLIENT_PATHS["codex"])
        require(raw is not None, INVALID)
        servers = tomllib.loads(raw.decode("utf-8")).get("mcp_servers")
        expected = dict(spec(self.entry, self.binding), enabled_tools=[NAME])
        require(isinstance(servers, dict) and servers.get(SERVER) == expected, INVALID)
        return raw

    @command_map_reads()
    def lookup(self):
        before = self.registered()
        _, store, workspace = self.entry.workspace(self.root, readonly=True, allow_registration=False,
                                                   observe_git=True)
        with closing(store):
            require(self.root == workspace.root.resolve(strict=True)
                    and self.binding == (store.project, store.instance, workspace.workspace), INVALID)
            result = summary(resume_status(store, workspace))
            require(before == self.registered(), INVALID)
            self.entry.lease.check()
            return result

    def call(self, params):
        try:
            require(type(params) is dict and params.keys() <= {"name", "arguments", "_meta"}
                    and params.get("name") == NAME and params.get("arguments", {}) == {}, INVALID)
            result = self.lookup()
            return {"content": [{"type": "text", "text": json.dumps(result)}], "structuredContent": result}
        except Exception:
            return {"isError": True, "content": [{"type": "text", "text": ui_text(
                "현재 상태를 확인할 수 없습니다. 연결과 조회 설정을 확인하세요.",
                "Current status is unknown. Check the connection and status registration.")}]}

    def close(self):
        pass  # No store, runtime lock or browser survives a call.


def serve(entry, binding):
    try:
        session = Status(entry, tuple(binding.split(":")))
        chat.serve_stdio(session, sys.stdin.buffer, sys.stdout,
                         profile=("colvia-status", INSTRUCTIONS, TOOL, session.call))
        return 0
    except Exception:
        return 2
