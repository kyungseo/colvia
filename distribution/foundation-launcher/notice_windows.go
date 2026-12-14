// Source-reused native callback/window; foundation manager supplies identity and detail.
package main

import (
	"encoding/hex"
	"encoding/json"
	"errors"
	"runtime"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

var noticeRoot string
var noticeLanguage = "en"

func noticeLabel(ko, en string) string {
	if noticeLanguage == "ko" {
		return ko
	}
	return en
}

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

func noticeWindow(self, root string, identityCommand []string) error {
	noticeRoot = root
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	syscall.NewLazyDLL("kernel32.dll").NewProc("FreeConsole").Call()
	raw, err := noticeReadCommand(identityCommand, "notice-identity", "--ui-context")
	if err != nil {
		return err
	}
	var identity struct {
		App      string `json:"app"`
		CLSID    string `json:"cls"`
		Language string `json:"language"`
	}
	if err := json.Unmarshal([]byte(raw), &identity); err != nil || identity.App == "" || identity.CLSID == "" ||
		(identity.Language != "ko" && identity.Language != "en") {
		return errors.New(noticeLabel("등록한 알림 앱 정보를 확인해 주세요.", "Check the registered notification app."))
	}
	noticeLanguage = identity.Language
	appID = identity.App
	hr, _, _ := ole.NewProc("CLSIDFromString").Call(ptr(utf(identity.CLSID)), ptr(&cls))
	if int32(hr) < 0 {
		return errors.New(noticeLabel("알림 앱 식별값을 확인해 주세요.", "Check the notification app identity."))
	}
	add := syscall.NewCallback(func(self uintptr) uintptr { return 2 })
	release := syscall.NewCallback(func(self uintptr) uintptr { return 1 })
	ftable = [5]uintptr{syscall.NewCallback(qi), add, release, syscall.NewCallback(create), syscall.NewCallback(func(a, b uintptr) uintptr { return 0 })}
	ctable = [4]uintptr{ftable[0], add, release, syscall.NewCallback(activate)}
	factory.vt = &ftable[0]
	callback.vt = &ctable[0]
	hr, _, _ = ole.NewProc("CoInitializeEx").Call(0, 0)
	if int32(hr) < 0 {
		return errors.New(noticeLabel("Windows 알림 수신을 시작할 수 없습니다.", "Could not start the Windows notification receiver."))
	}
	defer ole.NewProc("CoUninitialize").Call()
	var cookie uint32
	hr, _, _ = ole.NewProc("CoRegisterClassObject").Call(ptr(&cls), ptr(&factory), 4, 1, ptr(&cookie))
	if int32(hr) < 0 {
		return errors.New(noticeLabel("Windows 알림 수신기를 등록할 수 없습니다.", "Could not register the Windows notification receiver."))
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
				left, top := uintptr(0x80000000), uintptr(0) // CW_USEDEFAULT when the work area is unavailable.
				if work.right > work.left && work.bottom > work.top {
					areaWidth, areaHeight := int(work.right-work.left), int(work.bottom-work.top)
					width = min(width, areaWidth)
					height = min(height, areaHeight)
					left = uintptr(int(work.left) + (areaWidth-width)/2)
					top = uintptr(int(work.top) + (areaHeight-height)/2)
				}
				window, _, _ = user.NewProc("CreateWindowExW").Call(0x10000, ptr(class), ptr(utf(noticeLabel("Colvia · 맡긴 작업", "Colvia · Delegated Work"))),
					0x00cf0000, left, top, uintptr(width), uintptr(height), 0, 0, module, 0)
				if window == 0 {
					return errors.New(noticeLabel("상세 창을 열 수 없습니다.", "Could not open the detail window."))
				}
				view.window = window
				activeNoticeView = view
				if !view.controls() {
					user.NewProc("DestroyWindow").Call(window)
					return errors.New(noticeLabel("상세 내용을 표시할 수 없습니다.", "Could not display the details."))
				}
				view.layout()
			}
			activeNoticeView.show(noticeMessage(noticeLabel("맡긴 작업", "Delegated Work"), noticeLabel("기록 확인 중", "Checking the record"), noticeLabel("이 알림과 연결된 작업 기록을 확인하고 있습니다.", "Checking the Work linked to this notification.")))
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
					view := noticeMessage(noticeLabel("이전 알림", "Earlier notification"), noticeLabel("프로젝트 확인 필요", "Check the project"), noticeLabel("프로젝트에서 해당 작업의 결과를 다시 확인해 주세요.", "Open this Work in the project to review its result."))
					results <- rendered{n, view, true}
					return
				}
				read := func(args ...string) (string, error) { return noticeRead(self, args...) }
				current, target, currentErr, originalErr := readNoticeViews(read, event, digest)
				if originalErr != nil {
					view := noticeMessage(noticeLabel("알림을 열 수 없습니다", "Could not open the notification"), noticeLabel("기록 확인 필요", "Check the Work record"), noticeFailureText(originalErr))
					results <- rendered{n, view, true}
					return
				}
				if target != nil {
					// Add a navigation action only after its Windows surface proves exact resume.
					current.NextAction += "\n\n" + noticeLabel(
						"이 창에서 원래 대화를 열 수 없습니다. 기존 대화를 직접 열거나 다른 대화에서 이 Work를 확인하세요.",
						"Open the original chat directly, or look up this Work in another chat.")
				}
				if currentErr != nil {
					current.Tone = "attention"
					current.Status += noticeLabel(" · 현재 상태 확인 필요", " · Current state unconfirmed")
					current.NextAction = noticeFailureText(currentErr)
				}
				results <- rendered{n, current, true}
			}(sequence, id)
		}
	}
	return nil
}
