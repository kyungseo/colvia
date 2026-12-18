package main

import (
	"encoding/json"
	"errors"
	"reflect"
	"strings"
	"testing"
)

func TestNoticeReturnClients(t *testing.T) {
	save := noticeVerifiedReturns
	defer func() { noticeVerifiedReturns = save }()
	id := "09c0aaab-2211-4222-8aca-bb3030303030"
	for client, args := range map[string][]string{
		"codex-app": {"codex://threads/" + id}, "codex-cli": {"--no-daemon", "resume", id}, "claude-cli": {"--resume", id}, "claude-desktop": {"--desktop", "--resume", id},
	} {
		target := noticeChatTarget{client, id, "C:\\두 대화 & (A)"}
		got, ok := returnArgs(target)
		if !ok || !reflect.DeepEqual(args, got) {
			t.Fatal(client, got)
		}
		for _, arch := range []string{"amd64", "arm64"} {
			noticeVerifiedReturns = arch + ":" + client
			if !qualifiedReturn(arch, &target) || qualifiedReturn("386", &target) || qualifiedReturn(arch, nil) {
				t.Fatal("arch gate")
			}
			noticeVerifiedReturns = ""
			if qualifiedReturn(arch, &target) {
				t.Fatal("unqualified")
			}
		}
		for _, bad := range []string{"", "x", "../abc", id + " & calc", id + "\n", id + "/extra"} {
			target.Session = bad
			if _, ok := returnArgs(target); ok {
				t.Fatal("invalid session")
			}
		}
	}
}

func TestNoticeReturnRechecksOnlySelectedEvent(t *testing.T) {
	event, digest := strings.Repeat("a", 32), strings.Repeat("b", 64)
	target := noticeChatTarget{"codex-cli", "09c0aaab-2211-4222-8aca-bb3030303030", "C:\\Project"}
	r := &noticeReturn{key: event + ":" + digest, target: target}
	if !r.begin() || r.begin() {
		t.Fatal("double click")
	}
	if !r.current(r, false) || r.current(nil, false) || r.current(r, true) || r.current(&noticeReturn{key: r.key, target: target, busy: true}, false) {
		t.Fatal("stale selection")
	}
	for i, other := range []noticeChatTarget{target, {"claude-cli", target.Session, target.Directory}, {target.Client, target.Session, "C:\\Other"}, {target.Client, "09c0aaab-2211-4222-8aca-bb3030303031", target.Directory}, {}} {
		count := 0
		ok := r.recheck(func(a ...string) (string, error) {
			count++
			if !reflect.DeepEqual(a, []string{"notice-detail", "--event", event, "--route-sha256", digest, "--chat-view"}) {
				t.Fatal("wrong event")
			}
			raw, _ := json.Marshal(map[string]any{"view": noticeMessage("A", "pending", ""), "chat": map[string]string{"client": other.Client, "session_id": other.Session, "directory": other.Directory}})
			return string(raw), nil
		})
		if count != 1 || ok != (i == 0) {
			t.Fatal("wrong target", i)
		}
	}
	if r.recheck(func(...string) (string, error) { return "", errors.New("gone") }) {
		t.Fatal("read error")
	}
	r.key = event
	if r.recheck(func(...string) (string, error) { t.Fatal("legacy read"); return "", nil }) {
		t.Fatal("legacy")
	}
}

func TestReturnRecoveryIsClientSpecific(t *testing.T) {
	for _, lang := range []string{"ko", "en"} {
		for client, needle := range map[string]string{"codex-app": "Codex", "claude-desktop": "Code", "codex-cli": "codex --no-daemon resume", "claude-cli": "claude --resume"} {
			for _, state := range []returnProblem{returnUnavailable, returnStart} {
				text := returnHelp(lang, client, state)
				if !strings.Contains(text, needle) || (strings.Contains(text, "resume") != strings.HasSuffix(client, "-cli")) {
					t.Fatal(client, state, text)
				}
				if lang == "en" && strings.ContainsAny(text, "대화") {
					t.Fatal(text)
				}
			}
			got := returnHelp(lang, client, returnRequested)
			if (got == "") != (client == "claude-cli") {
				t.Fatal(client, got)
			}
			seen := map[string]bool{}
			for _, state := range []returnProblem{returnOrigin, returnFolder, returnImage, returnDisk} {
				text := returnHelp(lang, client, state)
				if text == "" || seen[text] || strings.Contains(text, "resume") {
					t.Fatal(text)
				}
				seen[text] = true
			}
		}
	}
}

func TestVerifiedWindowsTerminals(t *testing.T) {
	for _, pair := range [][2]string{{"amd64", "codex-cli"}, {"amd64", "claude-cli"}, {"arm64", "codex-cli"}} {
		target := noticeChatTarget{Client: pair[1], Session: "09c0aaab-2211-4222-8aca-bb3030303030", Directory: "C:\\Project"}
		if !qualifiedReturn(pair[0], &target) {
			t.Fatal("missing verified terminal", pair)
		}
	}
}

func TestEmbeddedReturnOnlyForLocalCodexCLI(t *testing.T) {
	for _, client := range []string{"codex-app", "codex-cli", "claude-cli", "claude-desktop"} {
		target := noticeChatTarget{client, "09c0aaab-2211-4222-8aca-bb3030303030", "C:\\Project"}
		args, ok := returnArgs(target)
		if !ok || strings.Contains(strings.Join(args, " "), "--no-daemon") != (client == "codex-cli") {
			t.Fatal(client, args)
		}
		for _, lang := range []string{"ko", "en"} {
			for _, state := range []returnProblem{returnUnavailable, returnStart} {
				if strings.Contains(returnHelp(lang, client, state), "codex --no-daemon resume") != (client == "codex-cli") {
					t.Fatal(client, lang, state)
				}
			}
		}
	}
}
