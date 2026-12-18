package main

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

const noticeReturnID = 1003

type returnLaunch struct {
	request *noticeReturn
	image   string
	locks   []syscall.Handle
	problem returnProblem
}

func (l *returnLaunch) close() {
	for _, h := range l.locks {
		syscall.CloseHandle(h)
	}
	l.locks = nil
}

// Hold each ancestor against rename/delete and reject reparse points. The
// executable itself must also be immutable while checking and creating it.
func (l *returnLaunch) pin(path string, directory bool) bool {
	if !windowsNoticeProjectPath(path) || filepath.Clean(path) != path {
		return false
	}
	root := filepath.VolumeName(path) + "\\"
	drive, _, _ := noticeKernel.NewProc("GetDriveTypeW").Call(ptr(utf(root)))
	if drive != 3 {
		return false
	}
	var paths []string
	for p := path; p != root; p = filepath.Dir(p) {
		if p == filepath.Dir(p) {
			return false
		}
		paths = append(paths, p)
	}
	for i := len(paths) - 1; i >= 0; i-- {
		dir := directory || i != 0
		share, access := uint32(syscall.FILE_SHARE_READ), uint32(syscall.GENERIC_READ)
		if dir {
			share |= syscall.FILE_SHARE_WRITE
			access = 0x80
		}
		h, err := syscall.CreateFile(utf(paths[i]), access, share, nil, syscall.OPEN_EXISTING, 0x02200000, 0)
		if err != nil {
			return false
		}
		l.locks = append(l.locks, h)
		var info syscall.ByHandleFileInformation
		if syscall.GetFileInformationByHandle(h, &info) != nil || info.FileAttributes&syscall.FILE_ATTRIBUTE_REPARSE_POINT != 0 || (info.FileAttributes&syscall.FILE_ATTRIBUTE_DIRECTORY != 0) != dir {
			return false
		}
	}
	return directory || len(paths) > 0
}

// Use native images from the installed layouts. Never execute npm wrappers,
// project tools, an unqualified command name or a shell association.
func noticeImage(t noticeChatTarget) string {
	if t.Client != "codex-cli" && t.Client != "claude-desktop" && t.Client != "claude-cli" {
		return ""
	}
	home, err := os.UserHomeDir()
	if err != nil || !windowsNoticeProjectPath(home) {
		return ""
	}
	var candidates []string
	add := func(base string, parts ...string) {
		if windowsNoticeProjectPath(base) {
			candidates = append(candidates, filepath.Join(base, filepath.Join(parts...)))
		}
	}
	if t.Client == "codex-cli" {
		target, native := "x86_64-pc-windows-msvc", "codex-win32-x64"
		if runtime.GOARCH == "arm64" {
			target, native = "aarch64-pc-windows-msvc", "codex-win32-arm64"
		}
		for _, base := range []string{os.Getenv("CODEX_HOME"), filepath.Join(home, ".codex")} {
			if !windowsNoticeProjectPath(base) {
				continue
			}
			standalone := filepath.Join(base, "packages", "standalone")
			p, e := filepath.EvalSymlinks(filepath.Join(standalone, "current"))
			if e == nil && strings.EqualFold(filepath.Dir(p), filepath.Join(standalone, "releases")) && strings.HasSuffix(p, "-"+target) {
				add(p, "bin", "codex.exe")
			}
		}
		// The vendor's standalone installer may not put its bin directory on PATH.
		if local := os.Getenv("LOCALAPPDATA"); windowsNoticeProjectPath(local) {
			programs := filepath.Join(local, "Programs", "OpenAI", "Codex")
			entries, _ := os.ReadDir(programs)
			var versions [][3]int
			for _, entry := range entries {
				if !entry.IsDir() {
					continue
				}
				parts := strings.Split(entry.Name(), ".")
				if len(parts) != 3 {
					continue
				}
				var version [3]int
				valid := true
				for i, part := range parts {
					n, e := strconv.Atoi(part)
					if e != nil || n < 0 || strconv.Itoa(n) != part {
						valid = false
						break
					}
					version[i] = n
				}
				if valid {
					versions = append(versions, version)
				}
			}
			slices.SortFunc(versions, func(a, b [3]int) int { return slices.Compare(b[:], a[:]) })
			for _, v := range versions {
				add(programs, strconv.Itoa(v[0])+"."+strconv.Itoa(v[1])+"."+strconv.Itoa(v[2]), "bin", "codex.exe")
			}
		}
		for _, pkg := range []string{"codex", native, filepath.Join("codex", "node_modules", "@openai", native)} {
			add(os.Getenv("APPDATA"), "npm", "node_modules", "@openai", pkg, "vendor", target, "bin", "codex.exe")
		}
		add(home, ".local", "bin", "codex.exe")
	} else {
		add(home, ".local", "bin", "claude.exe")
		// Both resume forms use the signed Claude Code CLI. Never execute
		// the desktop GUI as a CLI, even if its publisher matches.
		add(os.Getenv("LOCALAPPDATA"), "Microsoft", "WinGet", "Packages", "Anthropic.ClaudeCode_Microsoft.Winget.Source_8wekyb3d8bbwe", "claude.exe")
	}
	for _, path := range candidates {
		if info, e := os.Lstat(path); e == nil && info.Mode().IsRegular() {
			return path
		}
	}
	return ""
}

// The OS verifier and the packaged URI activator use fixed, non-interpolated
// code. No project data is supplied as script text or through profiles.
const checkReturnImage = `$ErrorActionPreference='Stop'
$s=Get-AuthenticodeSignature -LiteralPath $env:COLVIA_IMAGE
if ($s.Status -ne 'Valid' -or !$s.SignerCertificate) {exit 2}
if ($env:COLVIA_CLIENT -eq 'codex-cli') {
 $q=[char]34
 if ($s.SignerCertificate.Subject -cne ('CN='+$q+'OpenAI OpCo, LLC'+$q+', O='+$q+'OpenAI OpCo, LLC'+$q+', L=San Francisco, S=California, C=US')) {exit 3}
} else {
 $h=[BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($s.SignerCertificate.RawData)).Replace('-','').ToLowerInvariant()
 if ($h -cne '2cdf778dedb1386ae824af40644a2e0a914c3c3c185079487072536771c843ef') {exit 4}
}
exit 0`

const openCodexPackage = `$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$o=[Windows.System.LauncherOptions,Windows.System,ContentType=WindowsRuntime]::new()
$o.TargetApplicationPackageFamilyName='OpenAI.Codex_2p2nqsd0c76g0'
$o.DisplayApplicationPicker=$false
$o.TreatAsUntrusted=$false
$op=[Windows.System.Launcher,Windows.System,ContentType=WindowsRuntime]::LaunchUriAsync([Uri]$env:COLVIA_URI,$o)
$m=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq ('IAsyncOperation'+[char]96+'1') } | Select-Object -First 1
if (!$m.MakeGenericMethod([bool]).Invoke($null,@($op)).GetAwaiter().GetResult()){exit 2}
exit 0`

func returnSystemCommand(ctx context.Context, script string, env ...string) *exec.Cmd {
	var buf [32768]uint16
	n, _, _ := noticeKernel.NewProc("GetSystemDirectoryW").Call(ptr(&buf[0]), uintptr(len(buf)))
	if n == 0 || n >= uintptr(len(buf)) {
		return nil
	}
	system := syscall.UTF16ToString(buf[:n])
	cmd := exec.CommandContext(ctx, filepath.Join(system, "WindowsPowerShell", "v1.0", "powershell.exe"), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script)
	cmd.Dir = system
	cmd.Env = append([]string{"SystemRoot=" + filepath.Dir(system), "PATH=" + system, "WINDIR=" + filepath.Dir(system)}, env...)
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x08000000, HideWindow: true}
	return cmd
}

func (l *returnLaunch) prepare(self string) bool {
	t := l.request.target
	l.problem = returnFolder
	if !qualifiedReturn(runtime.GOARCH, &t) || !l.pin(t.Directory, true) {
		return false
	}
	l.problem = returnOrigin
	if !l.request.recheck(func(args ...string) (string, error) { return noticeRead(self, args...) }) {
		return false
	}
	if t.Client == "codex-app" {
		return true
	}
	l.problem = returnImage
	l.image = noticeImage(t)
	if l.image == "" || !l.pin(l.image, false) {
		return false
	}
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
	defer cancel()
	cmd := returnSystemCommand(ctx, checkReturnImage, "COLVIA_CLIENT="+t.Client, "COLVIA_IMAGE="+l.image)
	return cmd != nil && cmd.Run() == nil
}

// Only an OS spawn error has Win32 semantics. A child exit code or a
// non-fatal PATH warning cannot identify a full volume.
func returnStartProblem(err error) returnProblem {
	if errors.Is(err, syscall.Errno(112)) || errors.Is(err, syscall.Errno(39)) {
		return returnDisk
	}
	return returnStart
}

type returnResult struct {
	launch          *returnLaunch
	ready, finished bool
}

// Only the UI thread commits the launch, after discarding obsolete responses.
func (l *returnLaunch) start(out chan<- returnResult) bool {
	t := l.request.target
	l.problem = returnStart
	args, ok := returnArgs(t)
	if !ok {
		return false
	}
	if t.Client == "codex-app" {
		ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
		cmd := returnSystemCommand(ctx, openCodexPackage, "COLVIA_URI="+args[0])
		if cmd == nil {
			cancel()
			return false
		}
		if err := cmd.Start(); err != nil {
			l.problem = returnStartProblem(err)
			cancel()
			return false
		}
		go func() { defer cancel(); out <- returnResult{l, cmd.Wait() == nil, true} }()
		return true
	}
	if l.image == "" {
		return false
	}
	line := syscall.EscapeArg(l.image) + " " + strings.Join(args, " ")
	var startup syscall.StartupInfo
	startup.Cb = uint32(unsafe.Sizeof(startup))
	var pi syscall.ProcessInformation
	// Explicit image, fresh console, no inherited handles. Only fixed tokens and
	// one validated UUID can enter the argument tail.
	if err := syscall.CreateProcess(utf(l.image), utf(line), nil, nil, false, 0x10, nil, utf(t.Directory), &startup, &pi); err != nil {
		l.problem = returnStartProblem(err)
		return false
	}
	syscall.CloseHandle(pi.Thread)
	go func() {
		defer syscall.CloseHandle(pi.Process)
		state, err := syscall.WaitForSingleObject(pi.Process, 2500)
		var code uint32
		ok := err == nil && (state == syscall.WAIT_TIMEOUT || (state == 0 && syscall.GetExitCodeProcess(pi.Process, &code) == nil && code == 0))
		out <- returnResult{l, ok, true}
	}()
	return true
}

func (v *noticeView) bindReturn(key string, t *noticeChatTarget) {
	v.back = nil
	if !qualifiedReturn(runtime.GOARCH, t) {
		if focused, _, _ := user.NewProc("GetFocus").Call(); focused == v.backButton {
			user.NewProc("SetFocus").Call(v.close)
		}
		user.NewProc("ShowWindow").Call(v.backButton, 0)
		return
	}
	v.back = &noticeReturn{key: key, target: *t}
	title := noticeLabel("원래 대화 열기", "Open original chat")
	if strings.HasSuffix(t.Client, "-cli") {
		title = noticeLabel("터미널에서 이어 열기", "Resume in terminal")
	}
	user.NewProc("SetWindowTextW").Call(v.backButton, ptr(utf(title)))
	user.NewProc("EnableWindow").Call(v.backButton, 1)
	user.NewProc("ShowWindow").Call(v.backButton, 5)
	v.layout()
}

func (v *noticeView) beginReturn() {
	if len(inbox) != 0 || !v.back.begin() {
		return
	}
	user.NewProc("EnableWindow").Call(v.backButton, 0)
	user.NewProc("SetFocus").Call(v.close)
	user.NewProc("SetWindowTextW").Call(v.backButton, ptr(utf(noticeLabel("확인 중…", "Checking…"))))
	l := &returnLaunch{request: v.back}
	self, out := v.self, v.returns
	go func() { out <- returnResult{l, l.prepare(self), false} }()
}

func (v *noticeView) finishReturn(result returnResult) {
	l := result.launch
	defer l.close()
	if !l.request.current(v.back, false) {
		return
	}
	if result.ready && !result.finished && len(inbox) == 0 && l.start(v.returns) {
		return
	}
	requested := result.ready && result.finished
	reason := l.problem
	if requested {
		user.NewProc("SetWindowTextW").Call(v.backButton, ptr(utf(noticeLabel("열기 요청함", "Open requested"))))
		reason = returnRequested
	} else {
		v.bindReturn("", nil)
	}
	guidance := returnHelp(noticeLanguage, l.request.target.Client, reason)
	if guidance == "" {
		return
	}
	v.nextLabel.text = noticeLabel("다음에 할 일", "Next action")
	v.next.text = strings.TrimSpace(guidance + "\n\n" + v.next.text)
	for _, field := range []*noticeField{&v.nextLabel, &v.next} {
		user.NewProc("SetWindowTextW").Call(field.handle, ptr(noticeText(field.text)))
	}
	v.layout()
	if requested {
		return
	}
	user.NewProc("SetFocus").Call(v.next.handle)
	v.scrollTo(int(v.nextLabel.rect.top))
}
