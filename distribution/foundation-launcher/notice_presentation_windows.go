package main

import (
	"encoding/json"
	"errors"
	"strconv"
	"strings"
	"syscall"
	"unsafe"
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

func noticeText(s string) *uint16 {
	s = strings.ReplaceAll(strings.ReplaceAll(s, "\x00", "�"), "\r\n", "\n")
	return utf(strings.ReplaceAll(s, "\n", "\r\n"))
}

func noticeMessage(title, status, text string) noticePresentation {
	return noticePresentation{Version: 1, Tone: "neutral", Title: title, Status: status, Result: text}
}

type noticeRect struct{ left, top, right, bottom int32 }
type noticePoint struct{ x, y int32 }
type noticeMinMax struct{ reserved, maxSize, maxPosition, minTrackSize, maxTrackSize noticePoint }
type noticeMessageSlot struct {
	hwnd           uintptr
	message        uint32
	wParam, lParam uintptr
	time           uint32
	point          noticePoint
	private        uint32
}

type noticeView struct {
	window, module                                                uintptr
	icon, brand, title, status, revision                          uintptr
	resultLabel, result, fileLabel, files, nextLabel, next, close uintptr
	font, heading, emphasis                                       uintptr
	dpi                                                           uint32
	tone                                                          string
}

var activeNoticeView *noticeView
var noticeGDI = syscall.NewLazyDLL("gdi32.dll")

func (v *noticeView) px(dp int) int {
	return (dp*int(v.dpi) + 48) / 96
}

func (v *noticeView) loadFonts() {
	v.releaseFonts()
	makeFont := func(size int, weight uintptr) uintptr {
		height := -v.px(size)
		font, _, _ := noticeGDI.NewProc("CreateFontW").Call(uintptr(height), 0, 0, 0, weight,
			0, 0, 0, 1, 0, 0, 5, 0, ptr(utf("Segoe UI")))
		return font
	}
	v.font, v.heading, v.emphasis = makeFont(14, 400), makeFont(23, 600), makeFont(14, 600)
	set := func(font uintptr, handles ...uintptr) {
		if font != 0 {
			for _, handle := range handles {
				user.NewProc("SendMessageW").Call(handle, 0x30, font, 1)
			}
		}
	}
	set(v.font, v.revision, v.result, v.files, v.next, v.close)
	set(v.heading, v.title)
	set(v.emphasis, v.brand, v.status, v.resultLabel, v.fileLabel, v.nextLabel)
}

func (v *noticeView) releaseFonts() {
	for _, font := range []uintptr{v.font, v.heading, v.emphasis} {
		if font != 0 {
			noticeGDI.NewProc("DeleteObject").Call(font)
		}
	}
}

func (v *noticeView) controls() bool {
	field := func(class, text string, styles, extra, id uintptr) uintptr {
		handle, _, _ := user.NewProc("CreateWindowExW").Call(extra, ptr(utf(class)), ptr(noticeText(text)),
			0x50000000|styles, 0, 0, 0, 0, v.window, id, v.module, 0)
		return handle
	}
	label := func(value string) uintptr { return field("STATIC", value, 0x4080, 0, 0) }
	read := func() uintptr { return field("EDIT", "", 0x210844, 0x200, 0) }
	v.icon = field("STATIC", "", 3, 0, 0) // SS_ICON
	v.brand = label("Colvia · 맡긴 작업")
	v.title, v.status, v.revision = label(""), label(""), label("")
	v.resultLabel, v.result = label("결과와 내 파일"), read()
	v.fileLabel = label("결과 파일")
	v.files = field("LISTBOX", "", 0x310101, 0x200, 0) // Scroll and keyboard focus; no sorting or activation.
	v.nextLabel, v.next = label("다음에 할 일"), read()
	v.close = field("BUTTON", "닫기", 0x10000, 0, 2)
	for _, item := range []uintptr{v.icon, v.brand, v.title, v.status, v.revision, v.resultLabel, v.result,
		v.fileLabel, v.files, v.nextLabel, v.next, v.close} {
		if item == 0 {
			return false
		}
	}
	v.loadFonts()
	v.loadIcon()
	return true
}

func (v *noticeView) loadIcon() {
	size := uintptr(v.px(22))
	icon, _, _ := user.NewProc("LoadImageW").Call(v.module, 101, 1, size, size, 0x8000)
	if icon != 0 {
		user.NewProc("SendMessageW").Call(v.icon, 0x170, icon, 0)
	}
}

func (v *noticeView) layout() {
	var client noticeRect
	ok, _, _ := user.NewProc("GetClientRect").Call(v.window, ptr(&client))
	if ok == 0 || client.right < 1 || client.bottom < 1 {
		return
	}
	pad, gap := v.px(22), v.px(8)
	width := max(1, int(client.right)-pad*2)
	place := func(handle uintptr, x, y, w, h int) {
		user.NewProc("MoveWindow").Call(handle, uintptr(x), uintptr(y), uintptr(w), uintptr(max(h, 1)), 1)
	}
	header := func(handle uintptr, y *int, height int) {
		h := v.px(height)
		place(handle, pad, *y, width, h)
		*y += h
	}
	y := pad
	place(v.icon, pad, y, v.px(22), v.px(22))
	place(v.brand, pad+v.px(30), y, width-v.px(30), v.px(22))
	y += v.px(22)
	header(v.title, &y, 35)
	header(v.status, &y, 23)
	header(v.revision, &y, 22)
	y += gap
	buttonW, buttonH := v.px(90), v.px(32)
	buttonY := int(client.bottom) - pad - buttonH
	nextHeight := v.px(51)
	nextY := buttonY - gap - nextHeight
	nextLabelY := nextY - v.px(23)
	header(v.resultLabel, &y, 23)
	remaining := nextLabelY - y - gap*3 - v.px(23)
	resultHeight := max(v.px(46), remaining*5/8)
	place(v.result, pad, y, width, resultHeight)
	y += resultHeight + gap
	header(v.fileLabel, &y, 23)
	place(v.files, pad, y, width, max(v.px(25), nextLabelY-y-gap))
	place(v.nextLabel, pad, nextLabelY, width, v.px(23))
	place(v.next, pad, nextY, width, nextHeight)
	place(v.close, pad+width-buttonW, buttonY, buttonW, buttonH)
}

func (v *noticeView) show(data noticePresentation) {
	v.tone = data.Tone
	set := func(handle uintptr, value string) {
		user.NewProc("SetWindowTextW").Call(handle, ptr(noticeText(value)))
	}
	set(v.title, data.Title)
	set(v.status, data.Status)
	set(v.revision, data.Revision)
	var result []string
	for _, line := range []string{data.Result, data.SourceImpact, data.Review} {
		if line != "" {
			result = append(result, line)
		}
	}
	set(v.result, strings.Join(result, "\n\n"))
	user.NewProc("SendMessageW").Call(v.files, 0x184, 0, 0) // LB_RESETCONTENT
	dc, _, _ := user.NewProc("GetDC").Call(v.files)
	var oldFont uintptr
	if dc != 0 && v.font != 0 {
		oldFont, _, _ = noticeGDI.NewProc("SelectObject").Call(dc, v.font)
	}
	longest := int32(0)
	add := func(value string) {
		label := noticeText(value)
		user.NewProc("SendMessageW").Call(v.files, 0x180, 0, ptr(label))
		size := noticePoint{}
		utf16, _ := syscall.UTF16FromString(strings.ReplaceAll(value, "\x00", "�"))
		if dc != 0 && len(utf16) > 0 {
			noticeGDI.NewProc("GetTextExtentPoint32W").Call(dc, ptr(label), uintptr(len(utf16)-1), ptr(&size))
			longest = max(longest, size.x)
		}
	}
	if len(data.Files) == 0 {
		add("이 알림에 표시할 결과 파일이 없습니다.")
	}
	for _, path := range data.Files {
		add(path)
	}
	if data.AdditionalFiles > 0 {
		add("그 밖의 파일 " + strconv.Itoa(data.AdditionalFiles) + "개는 프로젝트에서 확인하세요.")
	}
	user.NewProc("SendMessageW").Call(v.files, 0x194, uintptr(longest+int32(v.px(12))), 0)
	if dc != 0 {
		if oldFont != 0 {
			noticeGDI.NewProc("SelectObject").Call(dc, oldFont)
		}
		user.NewProc("ReleaseDC").Call(v.files, dc)
	}
	set(v.next, data.NextAction)
	user.NewProc("InvalidateRect").Call(v.status, 0, 1)
}

func noticeWindowProc(hwnd, message, wParam, lParam uintptr) uintptr {
	v := activeNoticeView
	if v == nil || v.window != hwnd {
		r, _, _ := user.NewProc("DefWindowProcW").Call(hwnd, message, wParam, lParam)
		return r
	}
	switch message {
	case 0x05: // WM_SIZE
		v.layout()
		return 0
	case 0x24: // WM_GETMINMAXINFO
		if lParam != 0 {
			info := (*noticeMinMax)(unsafe.Pointer(lParam))
			info.minTrackSize = noticePoint{int32(v.px(350)), int32(v.px(445))}
			return 0
		}
	case 0x2E0: // WM_DPICHANGED
		v.dpi = uint32(wParam & 0xffff)
		if v.dpi == 0 {
			v.dpi = 96
		}
		v.loadFonts()
		v.loadIcon()
		if lParam != 0 {
			rect := (*noticeRect)(unsafe.Pointer(lParam))
			user.NewProc("SetWindowPos").Call(hwnd, 0, uintptr(rect.left), uintptr(rect.top),
				uintptr(rect.right-rect.left), uintptr(rect.bottom-rect.top), 0x14)
		}
		v.layout()
		return 0
	case 0x111: // WM_COMMAND
		if wParam&0xffff == 2 {
			user.NewProc("DestroyWindow").Call(hwnd)
			return 0
		}
	case 0x138: // WM_CTLCOLORSTATIC
		if lParam == v.brand || lParam == v.status {
			type contrast struct {
				size, flags uint32
				scheme      uintptr
			}
			hc := contrast{size: uint32(unsafe.Sizeof(contrast{}))}
			ok, _, _ := user.NewProc("SystemParametersInfoW").Call(0x42, uintptr(hc.size), ptr(&hc), 0)
			if ok != 0 && hc.flags&1 == 0 {
				background, _, _ := user.NewProc("GetSysColor").Call(5)
				light := (background&0xff)+(background>>8&0xff)+(background>>16&0xff) > 384
				color := uintptr(0xBCC68C)
				if light {
					color = 0x5B5F1F
				}
				if lParam == v.status && v.tone == "attention" {
					color = 0x92D5FF
					if light {
						color = 0x155180
					}
				}
				noticeGDI.NewProc("SetTextColor").Call(wParam, color)
				noticeGDI.NewProc("SetBkColor").Call(wParam, background)
				brush, _, _ := user.NewProc("GetSysColorBrush").Call(5)
				return brush
			}
		}
	case 0x82: // WM_NCDESTROY
		v.releaseFonts()
	}
	r, _, _ := user.NewProc("DefWindowProcW").Call(hwnd, message, wParam, lParam)
	return r
}
