// Native, non-interactive setup entry for Colvia's WinGet package.
package main

import (
	"archive/zip"
	"bytes"
	_ "embed"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path"
	"path/filepath"
	"strings"
)

//go:embed seed.zip
var seed []byte

const (
	badInput    = 87
	diskFull    = 112
	unavailable = 1603
)

func parse(args []string) (bool, bool, error) {
	switch {
	case len(args) == 0:
		return false, false, nil
	case len(args) == 1 && args[0] == "--silent":
		return true, false, nil
	case len(args) == 1 && args[0] == "--silent-with-progress":
		return false, false, nil
	case len(args) == 1 && args[0] == "--uninstall":
		return false, true, nil
	default:
		return false, false, errors.New("use --silent, --silent-with-progress or --uninstall")
	}
}

func seedMember(name string) bool {
	if name == "." || !filepath.IsLocal(filepath.FromSlash(name)) || path.Clean(name) != name ||
		strings.ContainsAny(name, "\\\x00:") {
		return false
	}
	for _, part := range strings.Split(name, "/") {
		if part == ".." || strings.TrimRight(part, ". ") != part {
			return false
		}
	}
	return true
}

func unpack(root string, archive *zip.Reader) error {
	dirs := map[string]string{".": root}
	seen := map[string]bool{}
	for _, m := range archive.File {
		name := strings.ToLower(m.Name)
		if !seedMember(m.Name) || seen[name] || !m.Mode().IsRegular() || m.Flags&1 != 0 {
			return fmt.Errorf("invalid seed member %q", m.Name)
		}
		seen[name] = true
		dir := root
		prefix := ""
		for _, part := range strings.Split(path.Dir(m.Name), "/") {
			if part == "." {
				break
			}
			prefix = path.Join(prefix, part)
			if old, exists := dirs[strings.ToLower(prefix)]; exists {
				if old != filepath.Join(dir, part) {
					return errors.New("ambiguous seed directory spelling")
				}
				dir = old
				continue
			}
			dir = filepath.Join(dir, part)
			if err := privateDir(dir); err != nil {
				return err
			}
			dirs[strings.ToLower(prefix)] = dir
		}
		if err := expandMember(dir, m); err != nil {
			return err
		}
	}
	return nil
}

func expandMember(dir string, m *zip.File) error {
	member, err := m.Open()
	if err != nil {
		return err
	}
	defer member.Close()
	out, err := os.OpenFile(filepath.Join(dir, path.Base(m.Name)), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	n, copyErr := io.Copy(out, member)
	if err := errors.Join(copyErr, out.Close()); err != nil {
		return err
	}
	if uint64(n) != m.UncompressedSize64 {
		return errors.New("seed member length mismatch")
	}
	return nil
}

func setup(root string, quiet, removing bool) (int, error) {
	source, hold, err := lockedExecutable()
	if err != nil {
		return unavailable, err
	}
	defer hold.Close()
	archive, err := zip.NewReader(bytes.NewReader(seed), int64(len(seed)))
	if err != nil {
		return unavailable, err
	}
	var bytes uint64 = 16 * 1024 * 1024
	for _, m := range archive.File {
		bytes += m.UncompressedSize64
	}
	stage, err := prepareStage(filepath.Dir(root), bytes)
	if err != nil {
		return unavailable, err
	}
	if err := unpack(stage, archive); err != nil {
		return unavailable, errors.Join(err, os.RemoveAll(stage))
	}
	child := exec.Command(filepath.Join(stage, "payload", "runtime", "python.exe"), "-I", "-B",
		filepath.Join(stage, "winget_entry.py"), root, source)
	if removing {
		child.Args = append(child.Args, "--uninstall")
	}
	child.Dir = stage
	child.Stderr = os.Stderr
	if !quiet {
		child.Stdout = os.Stdout
		fmt.Println("Preparing Colvia. / Colvia를 준비합니다.")
	}
	runErr := child.Run()
	return setupResult(runErr, os.RemoveAll(stage))
}

func setupResult(runErr, cleanupErr error) (int, error) {
	var status *exec.ExitError
	if errors.As(runErr, &status) {
		return status.ExitCode(), cleanupErr
	}
	if runErr != nil {
		return unavailable, errors.Join(runErr, cleanupErr)
	}
	if cleanupErr != nil {
		return 0, fmt.Errorf("Colvia finished. Close Colvia setup processes, then check the remaining preparation folder. / "+
			"Colvia 작업은 완료됐습니다. 설치 프로세스를 닫고 남은 준비 폴더를 확인하세요. %w", cleanupErr)
	}
	return 0, nil
}

func main() {
	quiet, removing, err := parse(os.Args[1:])
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(badInput)
	}
	root, err := installationRoot()
	code := unavailable
	if err == nil {
		code, err = setup(root, quiet, removing)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		if code != 0 && isDiskFull(err) {
			code = diskFull
		}
	}
	os.Exit(code)
}
