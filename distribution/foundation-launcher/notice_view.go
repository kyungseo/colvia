package main

import (
	"encoding/hex"
	"encoding/json"
	"errors"
	"regexp"
	"strings"
)

type noticePresentation struct {
	Version         int      `json:"version"`
	Tone            string   `json:"tone"`
	Title           string   `json:"title"`
	Status          string   `json:"status"`
	Revision        string   `json:"revision"`
	Result          string   `json:"result"`
	SourceImpact    string   `json:"source_impact"`
	Review          string   `json:"review"`
	Files           []string `json:"files"`
	AdditionalFiles int      `json:"additional_files"`
	NextAction      string   `json:"next_action"`
}

func parseNoticePresentation(raw string) (noticePresentation, error) {
	var view noticePresentation
	err := json.Unmarshal([]byte(raw), &view)
	if err != nil || view.Version != 1 || view.Title == "" || view.Status == "" ||
		len(view.Files) > 20 || view.AdditionalFiles < 0 ||
		(view.Tone != "neutral" && view.Tone != "review" && view.Tone != "attention") {
		return noticePresentation{}, errors.New("notice-view-invalid")
	}
	return view, nil
}

func validNoticeKey(key string) bool {
	if len(key) != 32 || key != strings.ToLower(key) {
		return false
	}
	_, err := hex.DecodeString(key)
	return err == nil
}

func validNoticeReadArgs(args []string) bool {
	switch len(args) {
	case 1:
		return args[0] == "notice-identity"
	case 2:
		return args[0] == "notice-identity" && args[1] == "--ui-context"
	case 5, 6:
		if args[0] != "notice-detail" && args[0] != "notice-original" {
			return false
		}
		if len(args) == 6 && args[5] != "--view-model" &&
			(args[0] != "notice-detail" || args[5] != "--chat-view") {
			return false
		}
		return args[1] == "--event" && validNoticeKey(args[2]) &&
			args[3] == "--route-sha256" && digestPattern.MatchString(args[4])
	default:
		return false
	}
}

type noticeChatTarget struct {
	Client    string
	Session   string
	Directory string
}

var noticeChatSession = regexp.MustCompile("^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$")

func parseNoticeChatView(raw string) (noticePresentation, *noticeChatTarget, error) {
	var envelope struct {
		View json.RawMessage
		Chat json.RawMessage
	}
	if err := json.Unmarshal([]byte(raw), &envelope); err != nil {
		return noticePresentation{}, nil, errors.New("notice-view-invalid")
	}
	view, err := parseNoticePresentation(string(envelope.View))
	if err != nil {
		return noticePresentation{}, nil, err
	}
	return view, parseNoticeChatTarget(envelope.Chat), nil
}

// Read the current view first, which already verifies the historical event.
// Only a failed current view needs another verified lookup.
func readNoticeViews(read func(...string) (string, error), event, digest string) (noticePresentation, *noticeChatTarget, error, error) {
	raw, currentErr := read("notice-detail", "--event", event, "--route-sha256", digest, "--chat-view")
	if currentErr == nil {
		current, target, err := parseNoticeChatView(raw)
		if err == nil {
			return current, target, nil, nil
		}
		currentErr = err
	}
	raw, originalErr := read("notice-original", "--event", event, "--route-sha256", digest, "--view-model")
	if originalErr != nil {
		return noticePresentation{}, nil, currentErr, originalErr
	}
	original, originalErr := parseNoticePresentation(raw)
	return original, nil, currentErr, originalErr
}

func parseNoticeChatTarget(raw json.RawMessage) *noticeChatTarget {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(raw, &fields); err != nil || len(fields) != 3 {
		return nil
	}
	var target noticeChatTarget
	if json.Unmarshal(fields["client"], &target.Client) != nil ||
		json.Unmarshal(fields["session_id"], &target.Session) != nil ||
		json.Unmarshal(fields["directory"], &target.Directory) != nil {
		return nil
	}
	switch target.Client {
	case "codex-app", "codex-cli", "claude-desktop", "claude-cli":
	default:
		return nil
	}
	if !noticeChatSession.MatchString(target.Session) || !windowsNoticeProjectPath(target.Directory) {
		return nil
	}
	return &target
}

func windowsNoticeProjectPath(path string) bool {
	if len(path) < 3 || path[1:3] != ":\\" ||
		!(path[0] >= 'A' && path[0] <= 'Z' || path[0] >= 'a' && path[0] <= 'z') {
		return false
	}
	for _, c := range path[3:] {
		if c < 32 || strings.ContainsRune("/:\"<>|*?\u007f", c) {
			return false
		}
	}
	if len(path) == 3 {
		return true
	}
	for _, part := range strings.Split(path[3:], "\\") {
		if part == "" || strings.HasSuffix(part, ".") || strings.HasSuffix(part, " ") {
			return false
		}
	}
	return true
}

// noticeReadQueue lets only the most recent click display its result.
type noticeReadQueue struct {
	active, pending, current string
}

// A newly opened window needs a checking message even if it can reuse the read.
func (q *noticeReadQueue) selectKey(key string, opening bool) bool {
	if q.current == key && (q.active == key || q.pending == key) {
		return opening
	}
	q.current = key
	q.pending = key
	if q.active == key {
		q.pending = ""
	}
	return true
}

func (q *noticeReadQueue) start() string {
	if q.active != "" || q.pending == "" {
		return ""
	}
	q.active, q.pending = q.pending, ""
	return q.active
}

func (q *noticeReadQueue) finish(key string) bool {
	if key != q.active {
		return false
	}
	q.active = ""
	return key == q.current
}

func noticeMessage(title, status, text string) noticePresentation {
	return noticePresentation{Version: 1, Tone: "neutral", Title: title, Status: status, Result: text}
}
