// Source-reused native callback/window; foundation manager supplies identity and detail.
package main

import (
	"encoding/hex"
	"errors"
	"runtime"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

var noticeRoot string
var appID string
var cls syscall.GUID
var callbackID = syscall.GUID{Data1: 0x53e31837, Data2: 0x6600, Data3: 0x4a81, Data4: [8]byte{0x93, 0x95, 0x75, 0xcf, 0xfe, 0x74, 0x6f, 0x94}}
var unknown = syscall.GUID{Data4: [8]byte{0xc0, 0, 0, 0, 0, 0, 0, 0x46}}
var factoryID = syscall.GUID{Data1: 1, Data4: unknown.Data4}
var factory, callback struct{ vt *uintptr }
var ftable [5]uintptr
var ctable [4]uintptr
var inbox = make(chan string, 4)

func ptr[T any](p *T) uintptr { return uintptr(unsafe.Pointer(p)) }
func str(p uintptr, limit int) string {
	if p == 0 {
		return ""
	}
	a := unsafe.Slice((*uint16)(unsafe.Pointer(p)), limit)
	for i, c := range a {
		if c == 0 {
			return syscall.UTF16ToString(a[:i])
		}
	}
	return ""
}
func qi(self, iid, out uintptr) uintptr {
	if iid == 0 || out == 0 {
		return 0x80004003
	}
	target := (*uintptr)(unsafe.Pointer(out))
	*target = 0
	id := *(*syscall.GUID)(unsafe.Pointer(iid))
	if id != unknown && !(self == ptr(&factory) && id == factoryID) && !(self == ptr(&callback) && id == callbackID) {
		return 0x80004002
	}
	*target = self
	return 0
}
func create(self, outer, iid, out uintptr) uintptr {
	if outer != 0 {
		return 0x80040110
	}
	return qi(ptr(&callback), iid, out)
}
func activate(self, app, args, data, count uintptr) uintptr {
	key := str(args, 101)
	if str(app, 64) != appID || count != 0 || (len(key) != 34 && len(key) != 99) || (key[:2] != "v:" && key[:2] != "b:") {
		return 0x80070057
	}
	if _, err := hex.DecodeString(key[2:34]); err != nil || strings.ToLower(key) != key || (len(key) == 99 && (key[34] != ':' || !digestPattern.MatchString(key[35:]))) {
		return 0x80070057
	}
	select {
	case inbox <- key[2:]:
		return 0
	default:
		return 0x80004005
	}
}

var user = syscall.NewLazyDLL("user32.dll")
var ole = syscall.NewLazyDLL("ole32.dll")

func utf(s string) *uint16 {
	p, e := syscall.UTF16PtrFromString(s)
	if e != nil {
		panic(e)
	}
	return p
}

// Use a native resizable top-level window with standard Windows controls.
func registerNoticeWindow() (*uint16, uintptr, error) {
	module, _, err := syscall.NewLazyDLL("kernel32.dll").NewProc("GetModuleHandleW").Call(0)
	if module == 0 {
		return nil, 0, err
	}
	name := utf("ColviaWorkNoticeWindow")
	type windowClass struct {
		size, style                        uint32
		procedure                          uintptr
		classExtra, windowExtra            int32
		instance, icon, cursor, background uintptr
		menu, name                         *uint16
		smallIcon                          uintptr
	}
	cursor, _, _ := user.NewProc("LoadCursorW").Call(0, 32512)
	wc := windowClass{procedure: syscall.NewCallback(noticeWindowProc), instance: module, cursor: cursor, background: 6, name: name}
	// Resource 101 is bundled with this executable. Icon failure must not block review.
	loadIcon := func(metricX, metricY uintptr) uintptr {
		w, _, _ := user.NewProc("GetSystemMetrics").Call(metricX)
		h, _, _ := user.NewProc("GetSystemMetrics").Call(metricY)
		icon, _, _ := user.NewProc("LoadImageW").Call(module, 101, 1, w, h, 0x8000) // LR_SHARED
		return icon
	}
	wc.icon = loadIcon(11, 12)      // SM_CXICON, SM_CYICON
	wc.smallIcon = loadIcon(49, 50) // SM_CXSMICON, SM_CYSMICON
	wc.size = uint32(unsafe.Sizeof(wc))
	atom, _, err := user.NewProc("RegisterClassExW").Call(ptr(&wc))
	if atom == 0 {
		return nil, 0, err
	}
	return name, module, nil
}

func noticeWindow(self string, root string) error {
	noticeRoot = root
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	syscall.NewLazyDLL("kernel32.dll").NewProc("FreeConsole").Call()
	ids, err := noticeRead(self, "notice-identity")
	if err != nil {
		return err
	}
	fields := strings.Fields(ids)
	if len(fields) != 2 {
		return errors.New("등록한 알림 앱 정보를 확인해 주세요.")
	}
	appID = fields[0]
	hr, _, _ := ole.NewProc("CLSIDFromString").Call(ptr(utf(fields[1])), ptr(&cls))
	if int32(hr) < 0 {
		return errors.New("알림 앱 식별값을 확인해 주세요.")
	}
	add := syscall.NewCallback(func(self uintptr) uintptr { return 2 })
	release := syscall.NewCallback(func(self uintptr) uintptr { return 1 })
	ftable = [5]uintptr{syscall.NewCallback(qi), add, release, syscall.NewCallback(create), syscall.NewCallback(func(a, b uintptr) uintptr { return 0 })}
	ctable = [4]uintptr{ftable[0], add, release, syscall.NewCallback(activate)}
	factory.vt = &ftable[0]
	callback.vt = &ctable[0]
	hr, _, _ = ole.NewProc("CoInitializeEx").Call(0, 0)
	if int32(hr) < 0 {
		return errors.New("Windows 알림 수신을 시작할 수 없습니다.")
	}
	defer ole.NewProc("CoUninitialize").Call()
	var cookie uint32
	hr, _, _ = ole.NewProc("CoRegisterClassObject").Call(ptr(&cls), ptr(&factory), 4, 1, ptr(&cookie))
	if int32(hr) < 0 {
		return errors.New("Windows 알림 수신기를 등록할 수 없습니다.")
	}
	defer ole.NewProc("CoRevokeClassObject").Call(uintptr(cookie))
	setDPI := user.NewProc("SetProcessDpiAwarenessContext")
	if setDPI.Find() == nil {
		setDPI.Call(^uintptr(3)) // DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
	}
	class, module, err := registerNoticeWindow()
	if err != nil {
		return err
	}
	defer user.NewProc("UnregisterClassW").Call(ptr(class), module)
	var window uintptr
	var msg noticeMessageSlot
	activeNoticeView = nil
	defer func() { activeNoticeView = nil }()
	type rendered struct {
		sequence uint64
		view     noticePresentation
		final    bool
	}
	results := make(chan rendered, 4)
	var sequence uint64
	busy := false
	pending := ""
	deadline := time.Now().Add(time.Minute)
	for window != 0 || time.Now().Before(deadline) {
		for {
			ok, _, _ := user.NewProc("PeekMessageW").Call(ptr(&msg), 0, 0, 0, 1)
			if ok == 0 {
				break
			}
			if window != 0 {
				if msg.message == 0x100 && msg.wParam == 27 {
					ok, _, _ := user.NewProc("IsChild").Call(window, msg.hwnd)
					if ok != 0 || msg.hwnd == window {
						user.NewProc("DestroyWindow").Call(window)
						continue
					}
				}
				handled, _, _ := user.NewProc("IsDialogMessageW").Call(window, ptr(&msg))
				if handled != 0 {
					continue
				}
			}
			user.NewProc("TranslateMessage").Call(ptr(&msg))
			user.NewProc("DispatchMessageW").Call(ptr(&msg))
		}
		if window != 0 {
			ok, _, _ := user.NewProc("IsWindow").Call(window)
			if ok == 0 {
				return nil
			}
		}
		// Only the newest notification may replace the text in this window.
		select {
		case id := <-inbox:
			for queued := len(inbox); queued > 0; queued-- {
				id = <-inbox
			}
			sequence++
			pending = id
			opening := window == 0
			if opening {
				dpi := uintptr(96)
				dpiProc := user.NewProc("GetDpiForSystem")
				if dpiProc.Find() == nil {
					if value, _, _ := dpiProc.Call(); value != 0 {
						dpi = value
					}
				}
				view := &noticeView{module: module, dpi: uint32(dpi)}
				var work noticeRect
				user.NewProc("SystemParametersInfoW").Call(0x30, 0, ptr(&work), 0)
				width, height := view.px(690), view.px(590)
				if work.right > work.left && work.bottom > work.top {
					width = min(width, int(work.right-work.left))
					height = min(height, int(work.bottom-work.top))
				}
				window, _, _ = user.NewProc("CreateWindowExW").Call(0x10000, ptr(class), ptr(utf("Colvia · 맡긴 작업")),
					0x00cf0000, 0x80000000, 0, uintptr(width), uintptr(height), 0, 0, module, 0)
				if window == 0 {
					return errors.New("상세 창을 열 수 없습니다.")
				}
				view.window = window
				activeNoticeView = view
				if !view.controls() {
					user.NewProc("DestroyWindow").Call(window)
					return errors.New("상세 내용을 표시할 수 없습니다.")
				}
				view.layout()
			}
			activeNoticeView.show(noticeMessage("맡긴 작업", "기록 확인 중", "이 알림과 연결된 작업 기록을 확인하고 있습니다."))
			user.NewProc("ShowWindow").Call(window, 5)
			user.NewProc("SetForegroundWindow").Call(window)
			if opening {
				user.NewProc("SetFocus").Call(activeNoticeView.close)
			}
		case data := <-results:
			if data.final {
				busy = false
			}
			// A click already in the queue takes precedence over an older read.
			if data.sequence == sequence && len(inbox) == 0 {
				activeNoticeView.show(data.view)
			}
		default:
			time.Sleep(25 * time.Millisecond)
		}
		if !busy && pending != "" {
			id := pending
			pending = ""
			busy = true
			go func(n uint64, key string) {
				event, digest, ok := strings.Cut(key, ":")
				if !ok {
					view := noticeMessage("이전 알림", "프로젝트 확인 필요", "프로젝트에서 해당 작업의 결과를 다시 확인해 주세요.")
					results <- rendered{n, view, true}
					return
				}
				read := func(action string) (noticePresentation, error) {
					raw, err := noticeRead(self, action, "--event", event, "--route-sha256", digest, "--view-model")
					if err != nil {
						return noticePresentation{}, err
					}
					return parseNoticePresentation(raw)
				}
				original, err := read("notice-original")
				if err != nil {
					view := noticeMessage("알림을 열 수 없습니다", "기록 확인 필요", noticeFailureText(err))
					results <- rendered{n, view, true}
					return
				}
				results <- rendered{n, original, false}
				current, err := read("notice-detail")
				if err != nil {
					original.Tone = "attention"
					original.Status += " · 현재 상태 확인 필요"
					original.NextAction = noticeFailureText(err)
					current = original
				}
				results <- rendered{n, current, true}
			}(sequence, id)
		}
	}
	return nil
}
