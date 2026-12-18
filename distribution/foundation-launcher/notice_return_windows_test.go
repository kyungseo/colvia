package main

import (
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"testing"
)

func TestNoticeReturnImagePin(t *testing.T) {
	root := t.TempDir()
	path := filepath.Join(root, "probe.exe")
	if err := os.WriteFile(path, []byte("synthetic"), 0600); err != nil {
		t.Fatal(err)
	}
	l := &returnLaunch{}
	defer l.close()
	if !l.pin(root, true) || !l.pin(path, false) {
		t.Fatal("cannot hold native image")
	}
	if os.Rename(path, path+".changed") == nil {
		t.Fatal("image replaceable")
	}
	if os.WriteFile(path, []byte("other"), 0600) == nil {
		t.Fatal("image writable")
	}
	l.close()
	if err := os.Rename(path, path+".changed"); err != nil {
		t.Fatal(err)
	}
	if l.pin(path, false) || l.pin(root, false) {
		t.Fatal("missing file or directory accepted")
	}
}
func TestNoticeReturnNativeButton(t *testing.T) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	old, lang, prev := noticeVerifiedReturns, noticeLanguage, activeNoticeView
	defer func() { noticeVerifiedReturns, noticeLanguage, activeNoticeView = old, lang, prev }()
	class, module, err := registerNoticeWindow()
	if err != nil {
		t.Fatal(err)
	}
	defer user.NewProc("UnregisterClassW").Call(ptr(class), module)
	hwnd, _, _ := user.NewProc("CreateWindowExW").Call(0, ptr(class), ptr(utf("Synthetic")), 0x00cf0000, 0, 0, 350, 360, 0, 0, module, 0)
	if hwnd == 0 {
		t.Fatal("no window")
	}
	defer user.NewProc("DestroyWindow").Call(hwnd)
	v := &noticeView{window: hwnd, module: module, dpi: 96, name: class}
	activeNoticeView = v
	if !v.controls() {
		t.Fatal("no controls")
	}
	key := strings.Repeat("a", 32) + ":" + strings.Repeat("b", 64)
	for _, lang := range []string{"ko", "en"} {
		noticeLanguage = lang
		for _, client := range []string{"codex-app", "codex-cli", "claude-desktop", "claude-cli"} {
			target := noticeChatTarget{client, "09c0aaab-2211-4222-8aca-bb3030303030", "C:\\Project"}
			noticeVerifiedReturns = runtime.GOARCH + ":" + client
			v.show(noticeMessage("A", "Waiting", "Body A"))
			v.bindReturn(key, &target)
			if v.back == nil || !v.back.begin() {
				t.Fatal("missing target")
			}
			var a, b noticeRect
			user.NewProc("GetWindowRect").Call(v.backButton, ptr(&a))
			user.NewProc("GetWindowRect").Call(v.close, ptr(&b))
			if a.right <= a.left || a.right >= b.left || a.bottom != b.bottom {
				t.Fatal("button placement", a, b)
			}
			stale := v.back
			v.show(noticeMessage("B", "Waiting", "Body B"))
			v.finishReturn(returnResult{launch: &returnLaunch{request: stale}})
			if v.back != nil || v.title.text != "B" || v.next.text != "" {
				t.Fatal("stale action")
			}
			v.bindReturn(key, &target)
			if !v.back.begin() {
				t.Fatal("cannot start")
			}
			v.next.text = "keep prior guidance"
			v.finishReturn(returnResult{launch: &returnLaunch{request: v.back, problem: returnOrigin}})
			if !strings.Contains(v.next.text, "keep prior guidance") || !strings.Contains(v.next.text, returnHelp(lang, client, returnOrigin)) {
				t.Fatal(v.next.text)
			}
			if v.back != nil || v.next.text == "" || v.title.text != "B" || strings.Contains(v.next.text, target.Session) {
				t.Fatal("unsafe failure")
			}
		}
	}
}
func TestNoticeReturnInstalledLayouts(t *testing.T) {
	local := t.TempDir()
	t.Setenv("LOCALAPPDATA", local)
	t.Setenv("USERPROFILE", local)
	t.Setenv("APPDATA", local)
	t.Setenv("CODEX_HOME", "")
	put := func(part string) string {
		path := filepath.Join(local, filepath.FromSlash(part))
		if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte("probe only"), 0600); err != nil {
			t.Fatal(err)
		}
		return path
	}
	put("Programs/Claude/Claude.exe")
	if noticeImage(noticeChatTarget{Client: "claude-cli"}) != "" {
		t.Fatal("GUI used as CLI")
	}
	winget := put("Microsoft/WinGet/Packages/Anthropic.ClaudeCode_Microsoft.Winget.Source_8wekyb3d8bbwe/claude.exe")
	for _, client := range []string{"claude-cli", "claude-desktop"} {
		if noticeImage(noticeChatTarget{Client: client}) != winget {
			t.Fatal("missing CLI")
		}
	}
	put("Programs/OpenAI/Codex/0.9.0/bin/codex.exe")
	put("Programs/OpenAI/Codex/12.0.0-preview/bin/codex.exe")
	latest := put("Programs/OpenAI/Codex/0.10.0/bin/codex.exe")
	if noticeImage(noticeChatTarget{Client: "codex-cli"}) != latest {
		t.Fatal("standalone resolution")
	}
}

func TestReturnDiskProblemOnlyFromWin32(t *testing.T) {
	for _, n := range []syscall.Errno{112, 39} {
		if returnStartProblem(&os.PathError{Op: "launch", Err: n}) != returnDisk {
			t.Fatal(n)
		}
	}
	if returnStartProblem(syscall.Errno(5)) != returnStart {
		t.Fatal("access is not disk full")
	}
}
