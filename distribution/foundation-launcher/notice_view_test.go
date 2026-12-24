package main

import (
	"encoding/json"
	"errors"
	"reflect"
	"strings"
	"testing"
)

func TestNoticeChatReadKeepsNativeRouteBinding(t *testing.T) {
	event, digest := strings.Repeat("1", 32), strings.Repeat("a", 64)
	for _, tc := range []struct {
		action, key, hash, mode string
		allowed                 bool
	}{
		{"notice-original", event, digest, "--view-model", true},
		{"notice-detail", event, digest, "--view-model", true},
		{"notice-detail", event, digest, "--chat-view", true},
		{"notice-original", event, digest, "--chat-view", false},
		{"notice-detail", event, strings.ToUpper(digest), "--chat-view", false},
		{"notice-detail", event[:31], digest, "--chat-view", false},
		{"notice-detail", event, digest, "--session-id", false},
	} {
		args := []string{tc.action, "--event", tc.key, "--route-sha256", tc.hash, tc.mode}
		if validNoticeReadArgs(args) != tc.allowed {
			t.Fatalf("unexpected read decision for %v", args)
		}
	}
}

func TestNoticeChatViewKeepsCorrespondingDetailWhenNavigationUnavailable(t *testing.T) {
	const first = "02345678-abcd-4321-89ab-0123456789ab"
	const second = "12345678-abcd-4321-89ab-0123456789ab"
	const project = "C:\\work\\공개 자료"
	firstView := noticeMessage("First delivery", "Review 1", "Result")
	secondView := noticeMessage("Second delivery", "Review 2", "Later result")
	check := func(view noticePresentation, chat any, want *noticeChatTarget) {
		t.Helper()
		raw, err := json.Marshal(map[string]any{"view": view, "chat": chat})
		if err != nil {
			t.Fatal(err)
		}
		actual, target, err := parseNoticeChatView(string(raw))
		if err != nil || !reflect.DeepEqual(view, actual) || !reflect.DeepEqual(want, target) {
			t.Fatalf("view, target, or error did not match: %v", err)
		}
	}
	for _, client := range []string{"codex-app", "codex-cli", "claude-desktop", "claude-cli"} {
		check(firstView, map[string]string{"client": client, "session_id": first, "directory": project},
			&noticeChatTarget{client, first, project})
		check(secondView, map[string]string{"client": client, "session_id": second, "directory": project},
			&noticeChatTarget{client, second, project})
	}
	for _, path := range []string{"relative", "C:relative", "\\\\server\\share", "\\\\?\\C:\\other", "C:\\work\\..\\other", "C:\\work\\file:stream", "C:\\work\x00name"} {
		check(firstView, map[string]string{"client": "codex-app", "session_id": first, "directory": path}, nil)
	}
	check(firstView, nil, nil)
	check(firstView, map[string]string{"client": "unknown", "session_id": first, "directory": project}, nil)
	check(firstView, map[string]string{"client": "codex-app", "session_id": "not-a-uuid", "directory": project}, nil)
	check(firstView, map[string]string{"client": "codex-cli", "session_id": first, "home": project}, nil)
	if _, _, err := parseNoticeChatView("{\"view\":null,\"chat\":null}"); err == nil {
		t.Fatal("missing final detail accepted")
	}
}

func TestNoticeViewsUseOneVerifiedReadAndFallBackOnlyOnFailure(t *testing.T) {
	event := strings.Repeat("1", 32)
	digest := strings.Repeat("a", 64)
	model := "{\"version\":1,\"tone\":\"review\",\"title\":\"Pinned\",\"status\":\"Awaiting review\"}"
	for _, scenario := range []struct {
		name  string
		raw   string
		fails bool
		want  int
	}{
		{"current", "{\"View\":" + model + "}", false, 1},
		{"incomplete", "{\"View\":null}", false, 2},
		{"reader error", "", true, 2},
	} {
		t.Run(scenario.name, func(t *testing.T) {
			calls := 0
			read := func(args ...string) (string, error) {
				calls++
				if args[2] != event || args[4] != digest || !validNoticeReadArgs(args) {
					t.Fatalf("changed event or digest: %v", args)
				}
				if calls == 1 {
					if args[0] != "notice-detail" || args[5] != "--chat-view" {
						t.Fatalf("wrong initial lookup: %v", args)
					}
					if scenario.fails {
						return "", errors.New("unconfirmed current view")
					}
					return scenario.raw, nil
				}
				if args[0] != "notice-original" || args[5] != "--view-model" {
					t.Fatalf("wrong fallback: %v", args)
				}
				return model, nil
			}
			view, target, currentErr, originalErr := readNoticeViews(read, event, digest)
			if calls != scenario.want || (currentErr == nil) != (calls == 1) ||
				originalErr != nil || target != nil || view.Title != "Pinned" {
				t.Fatalf("calls=%d view=%+v target=%v errors=(%v,%v)", calls, view, target, currentErr, originalErr)
			}
		})
	}
}
