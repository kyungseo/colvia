package main

import (
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"unsafe"
)

var (
	kernel           = syscall.NewLazyDLL("kernel32.dll")
	security         = syscall.NewLazyDLL("advapi32.dll")
	isWow64Process2  = kernel.NewProc("IsWow64Process2")
	packageName      = kernel.NewProc("GetCurrentPackageFullName")
	diskSpace        = kernel.NewProc("GetDiskFreeSpaceExW")
	driveType        = kernel.NewProc("GetDriveTypeW")
	stringDescriptor = security.NewProc("ConvertStringSecurityDescriptorToSecurityDescriptorW")
)

func installationRoot() (string, error) {
	if os.Getenv("WSL_INTEROP") != "" || os.Getenv("WSL_DISTRO_NAME") != "" {
		return "", errors.New("run Colvia setup in native Windows")
	}
	var processMachine, nativeMachine uint16
	if err := isWow64Process2.Find(); err != nil {
		return "", err
	}
	ok, _, err := isWow64Process2.Call(^uintptr(0), uintptr(unsafe.Pointer(&processMachine)),
		uintptr(unsafe.Pointer(&nativeMachine)))
	if ok == 0 {
		return "", err
	}
	expected := uint16(0x8664)
	if runtime.GOARCH == "arm64" {
		expected = 0xaa64
	}
	if processMachine != 0 || nativeMachine != expected {
		return "", errors.New("the Colvia installer must match the native Windows architecture")
	}
	var length uint32
	if err := packageName.Find(); err != nil {
		return "", err
	}
	result, _, _ := packageName.Call(uintptr(unsafe.Pointer(&length)), 0)
	if result != 15700 {
		return "", errors.New("an unpackaged Windows user process is required")
	}
	elevated, _, _ := syscall.NewLazyDLL("shell32.dll").NewProc("IsUserAnAdmin").Call()
	if elevated != 0 {
		return "", errors.New("run Colvia setup without elevation")
	}
	root, err := defaultRoot()
	if err != nil {
		return "", err
	}
	parent := filepath.Dir(root)
	if packagedLocalAppData(parent) || packagedLocalAppData(os.Getenv("LOCALAPPDATA")) {
		return "", errors.New("packaged local application data is unsupported")
	}
	volume := filepath.VolumeName(parent)
	if !filepath.IsAbs(parent) || len(volume) != 2 || volume[1] != ':' {
		return "", errors.New("a local Windows application-data directory is required")
	}
	drive, _ := syscall.UTF16PtrFromString(volume + "\\")
	if kind, _, _ := driveType.Call(uintptr(unsafe.Pointer(drive))); kind != 3 {
		return "", errors.New("application data must reside on a fixed drive")
	}
	for parent != "." {
		name, err := syscall.UTF16PtrFromString(parent)
		if err != nil {
			return "", err
		}
		flags, err := syscall.GetFileAttributes(name)
		if err != nil {
			return "", err
		}
		if flags&syscall.FILE_ATTRIBUTE_REPARSE_POINT != 0 || flags&syscall.FILE_ATTRIBUTE_DIRECTORY == 0 {
			return "", errors.New("unsafe path to Windows application data")
		}
		next := filepath.Dir(parent)
		if next == parent {
			break
		}
		parent = next
	}
	return root, nil
}

// Detect the packaged-app cache layout, as the direct installer does.
func packagedLocalAppData(path string) bool {
	parts := strings.Split(strings.ToLower(strings.ReplaceAll(path, "/", "\\")), "\\")
	for n := 0; n+2 < len(parts); n++ {
		if parts[n] == "packages" && parts[n+1] != "" && parts[n+2] == "localcache" {
			return true
		}
	}
	return false
}

func prepareStage(parent string, needed uint64) (string, error) {
	name, err := syscall.UTF16PtrFromString(parent)
	if err != nil {
		return "", err
	}
	var available uint64
	ok, _, err := diskSpace.Call(uintptr(unsafe.Pointer(name)), uintptr(unsafe.Pointer(&available)), 0, 0)
	if ok == 0 {
		return "", err
	}
	if available < needed {
		return "", fmt.Errorf("seed requires %d bytes, available %d: %w", needed, available, syscall.Errno(112))
	}
	var random [16]byte
	if _, err := rand.Read(random[:]); err != nil {
		return "", err
	}
	stage := filepath.Join(parent, "Colvia-WinGet-"+hex.EncodeToString(random[:]))
	if err := privateDir(stage); err != nil {
		return "", err
	}
	return stage, nil
}

func privateDir(path string) error {
	token, err := syscall.OpenCurrentProcessToken()
	if err != nil {
		return err
	}
	defer token.Close()
	user, err := token.GetTokenUser()
	if err != nil {
		return err
	}
	sid, err := user.User.Sid.String()
	if err != nil {
		return err
	}
	sddl, err := syscall.UTF16PtrFromString("O:" + sid + "D:P(A;OICI;FA;;;" + sid + ")")
	if err != nil {
		return err
	}
	var descriptor uintptr
	ok, _, err := stringDescriptor.Call(uintptr(unsafe.Pointer(sddl)), 1, uintptr(unsafe.Pointer(&descriptor)), 0)
	if ok == 0 {
		return err
	}
	defer syscall.LocalFree(syscall.Handle(descriptor))
	name, err := syscall.UTF16PtrFromString(path)
	if err != nil {
		return err
	}
	attrs := syscall.SecurityAttributes{SecurityDescriptor: descriptor}
	attrs.Length = uint32(unsafe.Sizeof(attrs))
	return syscall.CreateDirectory(name, &attrs)
}

func lockedExecutable() (string, *os.File, error) {
	source, err := os.Executable()
	if err != nil {
		return "", nil, err
	}
	name, err := syscall.UTF16PtrFromString(source)
	if err != nil {
		return "", nil, err
	}
	handle, err := syscall.CreateFile(name, syscall.GENERIC_READ, syscall.FILE_SHARE_READ, nil,
		syscall.OPEN_EXISTING, syscall.FILE_FLAG_OPEN_REPARSE_POINT, 0)
	if err != nil {
		return "", nil, err
	}
	var info syscall.ByHandleFileInformation
	err = syscall.GetFileInformationByHandle(handle, &info)
	if err != nil || info.FileAttributes&syscall.FILE_ATTRIBUTE_REPARSE_POINT != 0 {
		syscall.CloseHandle(handle)
		return "", nil, errors.New("setup executable is not a regular file")
	}
	return source, os.NewFile(uintptr(handle), source), nil
}

func isDiskFull(err error) bool {
	return errors.Is(err, syscall.Errno(112)) || errors.Is(err, syscall.Errno(39)) || errors.Is(err, syscall.Errno(1295))
}
