package main

import (
	"strconv"
	"strings"
	"syscall"
	"unsafe"
)

const (
	noticeWhite   = 5  // COLOR_WINDOW
	noticeInk     = 8  // COLOR_WINDOWTEXT
	noticeNeutral = 15 // COLOR_BTNFACE
	noticeCloseID = 2
)

func noticeText(s string) *uint16 {
	s = strings.ReplaceAll(strings.ReplaceAll(s, "\x00", "�"), "\r\n", "\n")
	return utf(strings.ReplaceAll(s, "\n", "\r\n"))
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

type noticeField struct {
	selectable bool
	handle     uintptr
	text       string
	font       uintptr
	rect       noticeRect
}

type noticeScrollInfo struct {
	size, mask uint32
	min, max   int32
	page       uint32
	pos, track int32
}

type noticeView struct {
	backButton                                    uintptr
	back                                          *noticeReturn
	self                                          string
	returns                                       chan returnResult
	window, module, viewport, scroll, close, icon uintptr
	title, status, revision, summary              noticeField
	resultLabel, result, fileLabel, files         noticeField
	nextLabel, next                               noticeField
	font, heading, emphasis                       uintptr
	startingSize                                  noticePoint
	name                                          *uint16
	dpi                                           uint32
	offset, contentHeight, pageHeight             int
	cards                                         []noticeRect
	userSized, sizing, contrast                   bool
}

var activeNoticeView *noticeView
var noticeGDI = syscall.NewLazyDLL("gdi32.dll")

func (v *noticeView) px(dp int) int {
	return (dp*int(v.dpi) + 48) / 96
}

func (v *noticeView) loadFonts() {
	old := []uintptr{v.font, v.heading, v.emphasis}
	makeFont := func(size int, weight uintptr) uintptr {
		font, _, _ := noticeGDI.NewProc("CreateFontW").Call(uintptr(-v.px(size)), 0, 0, 0, weight,
			0, 0, 0, 1, 0, 0, 5, 0, ptr(utf("Segoe UI")))
		return font
	}
	v.font, v.heading, v.emphasis = makeFont(14, 400), makeFont(23, 600), makeFont(14, 600)
	v.title.font = v.heading
	for _, field := range []*noticeField{&v.status, &v.resultLabel, &v.fileLabel, &v.nextLabel} {
		field.font = v.emphasis
	}
	for _, field := range []*noticeField{&v.revision, &v.summary, &v.result, &v.files, &v.next} {
		field.font = v.font
	}
	for _, item := range v.fields() {
		user.NewProc("SendMessageW").Call(item.handle, 0x30, item.font, 1)
		if item.selectable {
			user.NewProc("SendMessageW").Call(item.handle, 0xD3, 3, 0) // EM_SETMARGINS, left and right
		}
	}
	user.NewProc("SendMessageW").Call(v.backButton, 0x30, v.font, 1)
	user.NewProc("SendMessageW").Call(v.close, 0x30, v.font, 1)
	freeNoticeFonts(old...)
}

func freeNoticeFonts(fonts ...uintptr) {
	for _, font := range fonts {
		if font != 0 {
			noticeGDI.NewProc("DeleteObject").Call(font)
		}
	}
}

func (v *noticeView) fields() []*noticeField {
	return []*noticeField{&v.title, &v.status, &v.revision, &v.summary, &v.resultLabel, &v.result,
		&v.fileLabel, &v.files, &v.nextLabel, &v.next}
}

func (v *noticeView) controls() bool {
	create := func(class *uint16, text string, parent, styles, extra, id uintptr) uintptr {
		handle, _, _ := user.NewProc("CreateWindowExW").Call(extra, ptr(class), ptr(noticeText(text)),
			0x40000000|styles, 0, 0, 0, 0, parent, id, v.module, 0)
		return handle
	}
	// The native content viewport clips one vertically scrolling surface.
	v.viewport = create(v.name, noticeLabel("상세 내용", "Details"), v.window, 0x16010000, 0x10000, 0)
	if v.viewport == 0 {
		return false
	}
	v.scroll = create(utf("SCROLLBAR"), "", v.window, 1, 0, 0)
	v.icon = create(utf("STATIC"), "", v.viewport, 3, 0, 0)
	v.backButton = create(utf("BUTTON"), "", v.window, 0x10000, 0, noticeReturnID)
	v.close = create(utf("BUTTON"), noticeLabel("닫기", "Close"), v.window, 0x10010000, 0, noticeCloseID)
	for _, field := range v.fields() {
		// A read-only EDIT preserves native selection and copying. The outer
		// viewport owns all scrolling instead of showing a scrollbar per pane.
		if field == &v.resultLabel || field == &v.fileLabel || field == &v.nextLabel {
			field.handle = create(utf("STATIC"), "", v.viewport, 0x80, 0, 0)
		} else {
			field.selectable = true
			field.handle = create(utf("EDIT"), "", v.viewport, 0x10804, 0, 0)
		}
		if field.handle == 0 {
			return false
		}
	}
	if v.scroll == 0 || v.icon == 0 || v.close == 0 || v.backButton == 0 {
		return false
	}
	v.loadFonts()
	v.loadIcon()
	v.setContrast()
	return true
}

func (v *noticeView) setContrast() {
	type contrast struct {
		size, flags uint32
		scheme      uintptr
	}
	state := contrast{size: uint32(unsafe.Sizeof(contrast{}))}
	ok, _, _ := user.NewProc("SystemParametersInfoW").Call(0x42, uintptr(state.size), ptr(&state), 0)
	v.contrast = ok == 0 || state.flags&1 != 0
}

func (v *noticeView) loadIcon() {
	size := uintptr(v.px(22))
	icon, _, _ := user.NewProc("LoadImageW").Call(v.module, 101, 1, size, size, 0x8000)
	if icon != 0 {
		user.NewProc("SendMessageW").Call(v.icon, 0x170, icon, 0)
	}
}

func (v *noticeView) measure(dc uintptr, field *noticeField, width int) int {
	width = max(1, width)
	previous, _, _ := noticeGDI.NewProc("SelectObject").Call(dc, field.font)
	var area noticeRect
	var height uintptr
	if field.selectable {
		// Native EDIT wrapping uses its own formatting margins and line-breaking
		// rules. Ask that control how many lines its text actually needs.
		user.NewProc("GetClientRect").Call(field.handle, ptr(&area))
		if int(area.right) != width {
			user.NewProc("SetWindowPos").Call(field.handle, 0, 0, 0, uintptr(width), uintptr(v.px(40)),
				0x2|0x4|0x8|0x10) // SWP_NOMOVE | SWP_NOZORDER | SWP_NOREDRAW | SWP_NOACTIVATE
		}
		lines, _, _ := user.NewProc("SendMessageW").Call(field.handle, 0xBA, 0, 0) // EM_GETLINECOUNT
		var line noticeRect
		lineHeight, _, _ := user.NewProc("DrawTextW").Call(dc, ptr(utf("Ag")), 2, ptr(&line),
			0x400|0x20) // DT_CALCRECT | DT_SINGLELINE
		height = max(1, lines) * lineHeight
	} else {
		area.right = int32(width)
		height, _, _ = user.NewProc("DrawTextW").Call(dc, ptr(noticeText(field.text)), ^uintptr(0), ptr(&area),
			0x400|0x800|0x10) // DT_CALCRECT | DT_NOPREFIX | DT_WORDBREAK
	}
	if previous != 0 {
		noticeGDI.NewProc("SelectObject").Call(dc, previous)
	}
	return max(v.px(18), int(height)+v.px(5))
}

func (v *noticeView) content(width int) {
	pad, gap, inset := v.px(22), v.px(10), v.px(14)
	y := pad
	v.cards = v.cards[:0]
	dc, _, _ := user.NewProc("GetDC").Call(v.viewport)
	if dc == 0 {
		return
	}
	defer user.NewProc("ReleaseDC").Call(v.viewport, dc)
	put := func(field *noticeField, left, right int) {
		field.rect = noticeRect{}
		if field.text != "" {
			h := v.measure(dc, field, right-left)
			field.rect = noticeRect{int32(left), int32(y), int32(right), int32(y + h)}
			y += h
		}
	}
	left, right := pad, max(pad+1, width-pad)
	if v.title.text != "" {
		put(&v.title, pad+v.px(30), right)
		y = max(y, pad+v.px(26))
	}
	put(&v.status, left, right)
	put(&v.revision, left, right)
	if v.summary.text != "" {
		y += v.px(4)
		put(&v.summary, left, right)
	}
	for _, pair := range [][2]*noticeField{{&v.resultLabel, &v.result}, {&v.fileLabel, &v.files}, {&v.nextLabel, &v.next}} {
		label, content := pair[0], pair[1]
		label.rect, content.rect = noticeRect{}, noticeRect{}
		if content.text == "" {
			continue
		}
		y += gap
		top := y
		y += v.px(10)
		innerRight := max(left+inset+1, right-inset)
		put(label, left+inset, innerRight)
		put(content, left+inset, innerRight)
		y += v.px(10)
		v.cards = append(v.cards, noticeRect{int32(left), int32(top), int32(right), int32(y)})
	}
	v.contentHeight = y + pad
}

func moveNoticeControl(handle uintptr, x, y, w, h int) {
	user.NewProc("MoveWindow").Call(handle, uintptr(x), uintptr(y), uintptr(max(1, w)), uintptr(max(1, h)), 1)
}

func (v *noticeView) layout() {
	var client noticeRect
	ok, _, _ := user.NewProc("GetClientRect").Call(v.window, ptr(&client))
	if ok == 0 || client.right < 1 || client.bottom < 1 || v.viewport == 0 || v.close == 0 {
		return
	}
	w, h := int(client.right), int(client.bottom)
	pad, buttonW, buttonH := v.px(22), v.px(94), v.px(34)
	footer := max(1, h-buttonH-pad*2)
	v.pageHeight = footer
	v.content(w)
	scrollWidth := 0
	if v.contentHeight > footer {
		scrollWidth = v.px(16)
		v.content(max(w-scrollWidth, 1))
	}
	moveNoticeControl(v.viewport, 0, 0, w-scrollWidth, footer)
	if scrollWidth != 0 {
		moveNoticeControl(v.scroll, w-scrollWidth, 0, scrollWidth, footer)
		user.NewProc("ShowWindow").Call(v.scroll, 5)
	} else {
		user.NewProc("ShowWindow").Call(v.scroll, 0)
	}
	if w < v.px(365) {
		pad = v.px(10)
		buttonW = v.px(75)
	}
	if v.back != nil {
		gap := v.px(10)
		backWidth := min(v.px(218), max(1, w-2*pad-buttonW-gap))
		moveNoticeControl(v.backButton, max(0, w-pad-buttonW-gap-backWidth), max(0, h-v.px(22)-buttonH), backWidth, buttonH)
	}
	moveNoticeControl(v.close, max(0, w-pad-buttonW), max(0, h-v.px(22)-buttonH), buttonW, buttonH)
	v.scrollTo(v.offset)
	user.NewProc("InvalidateRect").Call(v.window, 0, 1)
}

func (v *noticeView) scrollTo(offset int) {
	v.offset = min(max(offset, 0), max(0, v.contentHeight-v.pageHeight))
	info := noticeScrollInfo{mask: 7, max: int32(max(0, v.contentHeight-1)), page: uint32(v.pageHeight), pos: int32(v.offset)}
	info.size = uint32(unsafe.Sizeof(info))
	user.NewProc("SetScrollInfo").Call(v.scroll, 2, ptr(&info), 1) // SB_CTL
	moveNoticeControl(v.icon, v.px(22), v.px(22)-v.offset, v.px(22), v.px(22))
	user.NewProc("ShowWindow").Call(v.icon, 5)
	for _, field := range v.fields() {
		area := field.rect
		if field.text == "" || area.bottom <= area.top {
			user.NewProc("ShowWindow").Call(field.handle, 0)
			continue
		}
		moveNoticeControl(field.handle, int(area.left), int(area.top)-v.offset, int(area.right-area.left), int(area.bottom-area.top))
		user.NewProc("ShowWindow").Call(field.handle, 5)
	}
	user.NewProc("InvalidateRect").Call(v.viewport, 0, 1)
}

func (v *noticeView) scrollWheel(wParam uintptr) {
	delta := int(int16(wParam >> 16))
	v.scrollTo(v.offset - delta*v.px(54)/120)
}

func (v *noticeView) navigate(command uintptr) bool {
	switch command {
	case 0, 1:
		v.scrollTo(v.offset + (2*int(command)-1)*v.px(28))
	case 2, 3:
		v.scrollTo(v.offset + (2*int(command)-5)*max(v.px(28), v.pageHeight-v.px(28)))
	case 4, 5:
		info := noticeScrollInfo{mask: 0x10}
		info.size = uint32(unsafe.Sizeof(info))
		if ok, _, _ := user.NewProc("GetScrollInfo").Call(v.scroll, 2, ptr(&info)); ok != 0 {
			v.scrollTo(int(info.track))
		}
	case 6:
		v.scrollTo(0)
	case 7:
		v.scrollTo(v.contentHeight)
	default:
		return false
	}
	return true
}

func (v *noticeView) revealFocus() {
	handle, _, _ := user.NewProc("GetFocus").Call()
	for _, field := range v.fields() {
		if field.handle != handle || field.text == "" {
			continue
		}
		top, bottom := int(field.rect.top), int(field.rect.bottom)
		if top < v.offset {
			v.scrollTo(top)
		} else if bottom > v.offset+v.pageHeight {
			v.scrollTo(min(top, bottom-v.pageHeight))
		}
		return
	}
}

func (v *noticeView) show(data noticePresentation) {
	v.bindReturn("", nil)
	previousFocus, _, _ := user.NewProc("GetFocus").Call()
	v.title.text, v.status.text, v.revision.text, v.summary.text = data.Title, data.Status, data.Revision, data.Result
	if data.Tone == "attention" {
		attention := noticeLabel("확인 필요", "Needs attention")
		if v.status.text != "" {
			attention += " · " + v.status.text
		}
		v.status.text = attention
	}
	v.result.text = strings.TrimSpace(strings.Join([]string{data.SourceImpact, data.Review}, "\n\n"))
	v.files.text = strings.Join(data.Files, "\n")
	if data.AdditionalFiles > 0 {
		if v.files.text != "" {
			v.files.text += "\n"
		}
		count := strconv.Itoa(data.AdditionalFiles)
		v.files.text += noticeLabel("그 밖의 파일 "+count+"개는 프로젝트에서 확인하세요.",
			"See the project for "+count+" additional files.")
	}
	v.next.text = data.NextAction
	v.resultLabel.text, v.fileLabel.text, v.nextLabel.text = "", "", ""
	if v.result.text != "" {
		v.resultLabel.text = noticeLabel("결과와 내 파일", "Result and project files")
	}
	if v.files.text != "" {
		v.fileLabel.text = noticeLabel("결과 파일", "Result files")
	}
	if v.next.text != "" {
		v.nextLabel.text = noticeLabel("다음에 할 일", "Next action")
	}
	for _, field := range v.fields() {
		if field.handle == previousFocus && field.text == "" {
			user.NewProc("SetFocus").Call(v.close)
		}
		user.NewProc("SetWindowTextW").Call(field.handle, ptr(noticeText(field.text)))
	}
	v.offset = 0
	v.layout()
	v.fitToContent()
	v.revealFocus()
}

func noticeMonitorWork(window uintptr) (noticeRect, bool) {
	type monitorInfo struct {
		size          uint32
		monitor, work noticeRect
		flags         uint32
	}
	monitor, _, _ := user.NewProc("MonitorFromWindow").Call(window, 2)
	info := monitorInfo{}
	info.size = uint32(unsafe.Sizeof(info))
	ok, _, _ := user.NewProc("GetMonitorInfoW").Call(monitor, ptr(&info))
	return info.work, ok != 0 && info.work.right > info.work.left && info.work.bottom > info.work.top
}

func noticeClientSize(window uintptr) noticePoint {
	var rect noticeRect
	user.NewProc("GetClientRect").Call(window, ptr(&rect))
	return noticePoint{rect.right, rect.bottom}
}

func (v *noticeView) fitToContent() {
	if v.userSized || v.sizing {
		return
	}
	work, ok := noticeMonitorWork(v.window)
	if !ok {
		return
	}
	var window, client noticeRect
	user.NewProc("GetWindowRect").Call(v.window, ptr(&window))
	user.NewProc("GetClientRect").Call(v.window, ptr(&client))
	outer := int(window.bottom-window.top) - int(client.bottom)
	limit := int(work.bottom - work.top)
	maxHeight := min(limit, v.px(710))
	height := min(maxHeight, max(v.px(205), v.contentHeight+v.px(78)+outer))
	width := int(window.right - window.left)
	left := max(int(work.left), min(int(window.left), int(work.right)-width))
	top := max(int(work.top), min(int(window.top), int(work.bottom)-height))
	v.sizing = true
	user.NewProc("SetWindowPos").Call(v.window, 0, uintptr(left), uintptr(top), uintptr(width), uintptr(height), 0x14)
	v.sizing = false
}

func (v *noticeView) drawBackground(hwnd, dc uintptr) {
	var client noticeRect
	user.NewProc("GetClientRect").Call(hwnd, ptr(&client))
	base := uintptr(noticeNeutral)
	if v.contrast {
		base = noticeWhite
	}
	brush, _, _ := user.NewProc("GetSysColorBrush").Call(base)
	user.NewProc("FillRect").Call(dc, ptr(&client), brush)
	if hwnd == v.viewport {
		white, _, _ := user.NewProc("GetSysColorBrush").Call(noticeWhite)
		for _, card := range v.cards {
			card.top -= int32(v.offset)
			card.bottom -= int32(v.offset)
			user.NewProc("FillRect").Call(dc, ptr(&card), white)
		}
	}
}

func noticeWindowProc(hwnd, message, wParam, lParam uintptr) uintptr {
	v := activeNoticeView
	if v != nil && (v.window == hwnd || v.viewport == hwnd) {
		switch message {
		case 0x14: // WM_ERASEBKGND
			v.drawBackground(hwnd, wParam)
			return 1
		case 0x138, 0x133: // WM_CTLCOLORSTATIC, WM_CTLCOLOREDIT
			surface := uintptr(noticeWhite)
			if !v.contrast && (lParam == v.title.handle || lParam == v.status.handle ||
				lParam == v.revision.handle || lParam == v.summary.handle || lParam == v.icon) {
				surface = noticeNeutral
			}
			background, _, _ := user.NewProc("GetSysColor").Call(surface)
			foreground, _, _ := user.NewProc("GetSysColor").Call(noticeInk)
			noticeGDI.NewProc("SetTextColor").Call(wParam, foreground)
			noticeGDI.NewProc("SetBkColor").Call(wParam, background)
			brush, _, _ := user.NewProc("GetSysColorBrush").Call(surface)
			return brush
		case 0x20a: // WM_MOUSEWHEEL
			v.scrollWheel(wParam)
			return 0
		case 0x115: // WM_VSCROLL
			if hwnd == v.window && lParam == v.scroll && v.navigate(wParam&0xffff) {
				return 0
			}
		case 0x05: // WM_SIZE
			if hwnd == v.window {
				v.layout()
			}
		case 0x24: // WM_GETMINMAXINFO
			if hwnd == v.window && lParam != 0 {
				info := (*noticeMinMax)(unsafe.Pointer(lParam))
				info.minTrackSize = noticePoint{int32(v.px(350)), int32(v.px(205))}
				if work, ok := noticeMonitorWork(hwnd); ok {
					info.minTrackSize.x = min(info.minTrackSize.x, work.right-work.left)
					info.minTrackSize.y = min(info.minTrackSize.y, work.bottom-work.top)
				}
				return 0
			}
		case 0x231: // WM_ENTERSIZEMOVE
			if hwnd == v.window {
				v.startingSize = noticeClientSize(hwnd)
			}
		case 0x232: // WM_EXITSIZEMOVE
			if hwnd == v.window && v.startingSize != (noticePoint{}) {
				v.userSized = v.userSized || noticeClientSize(hwnd) != v.startingSize
				v.startingSize = noticePoint{}
			}
		case 0x15, 0x1a, 0x31a: // WM_SYSCOLORCHANGE, WM_SETTINGCHANGE, WM_THEMECHANGED
			if hwnd == v.window {
				v.setContrast()
				v.layout()
			}
		case 0x2e0: // WM_DPICHANGED
			if hwnd == v.window {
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
			}
		case 0x111: // WM_COMMAND
			if hwnd == v.window && wParam == noticeReturnID && lParam == v.backButton && v.backButton != 0 {
				v.beginReturn()
				return 0
			}
			if hwnd == v.window && wParam&0xffff == noticeCloseID {
				user.NewProc("DestroyWindow").Call(hwnd)
				return 0
			}
		case 0x82: // WM_NCDESTROY
			if hwnd == v.window {
				freeNoticeFonts(v.font, v.heading, v.emphasis)
			}
		}
	}
	r, _, _ := user.NewProc("DefWindowProcW").Call(hwnd, message, wParam, lParam)
	return r
}
