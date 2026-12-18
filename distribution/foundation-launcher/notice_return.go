package main

import (
	"strings"
)

// Qualification is per native build, never a setting supplied by a project.
// Probe binaries may select individual pairs at link time. Release builds use
// only pairs for which the original conversation was reached on that platform.
var noticeVerifiedReturns = "amd64:claude-cli,amd64:codex-cli,arm64:codex-cli"

func qualifiedReturn(arch string, t *noticeChatTarget) bool {
	if t == nil || (arch != "arm64" && arch != "amd64") || !noticeChatSession.MatchString(t.Session) || !windowsNoticeProjectPath(t.Directory) {
		return false
	}
	if _, ok := returnArgs(*t); !ok {
		return false
	}
	for _, pair := range strings.Split(noticeVerifiedReturns, ",") {
		if pair == arch+":"+t.Client {
			return true
		}
	}
	return false
}

// No command templates, prompt text or paths derived from notification data.
func returnArgs(t noticeChatTarget) ([]string, bool) {
	if !noticeChatSession.MatchString(t.Session) {
		return nil, false
	}
	switch t.Client {
	case "codex-app":
		return []string{"codex://threads/" + t.Session}, true
	case "codex-cli":
		// A notification must not provision a shared server just to revisit a local chat.
		return []string{"--no-daemon", "resume", t.Session}, true
	case "claude-cli":
		return []string{"--resume", t.Session}, true
	case "claude-desktop":
		return []string{"--desktop", "--resume", t.Session}, true
	}
	return nil, false
}

// Identity is a fresh pointer for every rendered detail, including A -> B -> A.
// Only the window thread changes busy or consumes the completed request.
type noticeReturn struct {
	key    string
	target noticeChatTarget
	busy   bool
}

func (r *noticeReturn) begin() bool {
	if r == nil || r.busy {
		return false
	}
	r.busy = true
	return true
}

func (r *noticeReturn) recheck(read func(...string) (string, error)) bool {
	event, digest, ok := strings.Cut(r.key, ":")
	args := []string{"notice-detail", "--event", event, "--route-sha256", digest, "--chat-view"}
	if !ok || !validNoticeReadArgs(args) {
		return false
	}
	raw, err := read(args...)
	if err != nil {
		return false
	}
	_, target, err := parseNoticeChatView(raw)
	return err == nil && target != nil && *target == r.target
}

func (r *noticeReturn) current(active *noticeReturn, pending bool) bool {
	return r != nil && r == active && r.busy && !pending
}

type returnProblem uint8

const (
	returnUnavailable returnProblem = iota
	returnFolder
	returnOrigin
	returnImage
	returnDisk
	returnStart
	returnRequested
)

// A successful activation acknowledges only the request. The client owns its
// UI, login and conversation lock. Never choose a different conversation.
func returnHelp(lang, client string, reason returnProblem) string {
	localize := func(ko, en string) string {
		if lang == "ko" {
			return ko
		}
		return en
	}
	switch reason {
	case returnFolder:
		return localize("원래 프로젝트 폴더를 확인할 수 없습니다. 폴더 위치와 접근 권한을 확인해 주세요.", "Check the location and permissions of the original project folder. Colvia could not verify it.")
	case returnOrigin:
		return localize("이 알림에 연결된 대화를 다시 확인할 수 없습니다. 프로젝트에서 해당 작업의 결과를 확인해 주세요.", "Colvia could not verify the original conversation again. Check the Work result in the project.")
	case returnImage:
		return localize("공식 실행 파일을 확인할 수 없습니다. 에이전트의 설치 상태를 확인해 주세요.", "Colvia could not verify the official executable. Check the agent installation.")
	case returnDisk:
		return localize("Windows에서 공간이 부족해 대화를 열지 못했습니다. 드라이브의 여유 공간을 확보한 뒤 알림을 다시 열어 주세요.", "Windows reported insufficient disk space. Free up space and reopen this notification.")
	}
	if reason == returnRequested {
		switch client {
		case "codex-app":
			return localize("다른 대화가 보이면 Codex 앱에서 같은 프로젝트의 원래 대화를 선택해 주세요.", "If a different chat appears, select the original conversation in the same project in the Codex app.")
		case "claude-desktop":
			return localize("로그인 화면이나 새 대화가 보이면 Claude에 로그인한 뒤 Code 탭에서 원래 대화를 선택해 주세요.", "If you see a sign-in screen or a new chat, sign in to Claude and select the original conversation in the Code tab.")
		case "codex-cli":
			return localize("대화가 읽기 전용으로 열리면 그 대화를 열어 둔 앱이나 터미널에서 이어가세요.", "If the chat opens read-only, continue in the app or terminal that already has it open.")
		default:
			return ""
		}
	}
	var advice string
	switch client {
	case "codex-app":
		advice = localize("Codex 앱에서 같은 프로젝트의 대화 목록을 열고 원래 대화를 선택해 주세요.", "In the Codex app, select the original chat from the conversation list for this project.")
	case "claude-desktop":
		advice = localize("Claude 앱의 Code 탭에서 같은 프로젝트의 원래 대화를 선택해 주세요. 로그인을 요청하면 먼저 로그인해 주세요.", "In the Claude app, sign in if prompted and select the original chat for this project in the Code tab.")
	case "codex-cli":
		advice = localize("원래 프로젝트 폴더의 터미널에서 codex --no-daemon resume 명령으로 기존 대화를 선택해 주세요.", "Run codex --no-daemon resume in the original project folder and select the existing conversation.")
	case "claude-cli":
		advice = localize("원래 프로젝트 폴더의 터미널에서 claude --resume을 실행하고 기존 대화를 선택해 주세요.", "Run claude --resume in the original project folder and select the existing conversation.")
	default:
		return ""
	}
	if reason == returnUnavailable {
		return localize("이 알림에서는 대화를 바로 열 수 없습니다. ", "Direct return is unavailable for this notification. ") + advice
	}
	return localize("원래 대화를 열지 못했습니다. ", "Could not open the original conversation. ") + advice
}
