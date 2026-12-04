//! Host-only mock to exercise native handle lifetime and failure propagation.
use super::*;
use std::cell::RefCell;
thread_local! {static PORT: RefCell<Port> = RefCell::new(Port::default());}
#[derive(Default)]
struct Port {
    live: Vec<usize>,
    calls: Vec<String>,
    next: usize,
    fail_open: usize,
    identity_shift: bool,
    after: bool,
}
fn log(event: String) {
    PORT.with(|p| p.borrow_mut().calls.push(event))
}
#[export_name = "CreateFileW"]
extern "system" fn open(_: *const u16, a: u32, s: u32, _: H, d: u32, f: u32, _: H) -> H {
    assert_eq!((d, f), (3, 0x02200000));
    PORT.with(|p| {
        let mut p = p.borrow_mut();
        p.next += 1;
        let h = p.next;
        p.calls.push(format!("open {h} {a:x} {s}"));
        if p.fail_open == h {
            return usize::MAX as H;
        }
        p.live.push(h);
        h as H
    })
}
#[export_name = "CloseHandle"]
extern "system" fn close(h: H) -> i32 {
    let h = h as usize;
    PORT.with(|p| {
        let mut p = p.borrow_mut();
        assert_eq!(p.live.pop(), Some(h));
        p.calls.push(format!("close {h}"))
    });
    1
}
#[export_name = "GetLastError"]
extern "system" fn error() -> u32 {
    32
}
#[export_name = "GetVolumeInformationByHandleW"]
unsafe extern "system" fn volume(
    h: H,
    _: *mut u16,
    _: u32,
    _: *mut u32,
    _: *mut u32,
    _: *mut u32,
    n: *mut u16,
    _: u32,
) -> i32 {
    log(format!("volume {}", h as usize));
    ptr::copy_nonoverlapping([78, 84, 70, 83, 0].as_ptr(), n, 5);
    1
}
#[export_name = "GetDriveTypeW"]
extern "system" fn drive(_: *const u16) -> u32 {
    log("drive".into());
    3
}
#[export_name = "GetFileInformationByHandleEx"]
unsafe extern "system" fn info(h: H, k: i32, p: H, _: u32) -> i32 {
    log(format!("info {} {k}", h as usize));
    let dir = h as usize == 1 || h as usize == 3;
    match k {
        1 => {
            (*p.cast::<Standard>()).directory_set(dir);
        }
        18 => {
            (*p.cast::<Id>()).volume = 1;
            (*p.cast::<Id>()).identifier[0] = PORT.with(|v| {
                let v = v.borrow();
                if v.after && v.identity_shift {
                    3
                } else {
                    2
                }
            });
        }
        9 | 0 => (),
        _ => unreachable!(),
    }
    1
}
impl Standard {
    unsafe fn directory_set(&mut self, dir: bool) {
        self.dir = dir as u8;
        self.size = 3;
        self.links = 1;
    }
}
#[export_name = "GetFinalPathNameByHandleW"]
unsafe extern "system" fn final_name(h: H, p: *mut u16, _: u32, _: u32) -> u32 {
    log(format!("final {}", h as usize));
    let path = if h as usize == 1 || h as usize == 3 {
        r"\\?\C:\"
    } else {
        r"\\?\C:\f"
    };
    let v: Vec<_> = path.encode_utf16().collect();
    ptr::copy_nonoverlapping(v.as_ptr(), p, v.len());
    v.len() as u32
}
unsafe extern "C" fn body(_: H, _: i64, used: *mut i64) -> i64 {
    log("body".into());
    PORT.with(|v| v.borrow_mut().after = true);
    used.write(3);
    0
}
unsafe extern "C" fn equal(_: *const u16, _: usize, _: *const u16, _: usize) -> i32 {
    0
}
fn trial(failure: usize, shift: bool) -> (i64, Vec<String>) {
    PORT.with(|p| {
        *p.borrow_mut() = Port {
            fail_open: failure,
            identity_shift: shift,
            ..Default::default()
        }
    });
    let v: Vec<Vec<_>> = [r"C:\", r"C:\f"]
        .iter()
        .map(|p| p.encode_utf16().chain([0]).collect())
        .collect();
    let names: Vec<_> = v
        .iter()
        .map(|p| Name {
            p: p.as_ptr(),
            len: p.len() - 1,
        })
        .collect();
    let mut result = State::default();
    let rc = unsafe { probe(names.as_ptr(), 2, 3, body, equal, &mut result) };
    let calls = PORT.with(|v| {
        let p = v.borrow();
        assert!(p.live.is_empty());
        p.calls.clone()
    });
    (rc, calls)
}
#[test]
fn normal_order() {
    let (rc, actual) = trial(0, false);
    assert_eq!(rc, 0);
    let mut expected = Vec::new();
    for (h, a, s) in [
        (1, 0x20080, 3),
        (2, 0x80, 1),
        (3, 0x20080, 3),
        (4, 0x80000080u32, 1),
    ] {
        expected.push(format!("open {h} {a:x} {s}"));
        checks(&mut expected, h);
    }
    expected.push("body".to_string());
    checks(&mut expected, 4);
    expected.extend(["close 4".into(), "close 3".into()]);
    checks(&mut expected, 2);
    expected.extend(["close 2".into(), "close 1".into()]);
    assert_eq!(actual, expected);
}
fn checks(events: &mut Vec<String>, h: usize) {
    events.extend([format!("volume {h}"), "drive".into()]);
    for k in [9, 18, 1, 0] {
        events.push(format!("info {h} {k}"))
    }
    events.push(format!("final {h}"))
}
#[test]
fn busy_leaf_closes_ancestors_in_reverse() {
    let (code, calls) = trial(4, false);
    assert_eq!(code, 32);
    assert!(!calls.contains(&"body".into()));
    assert_eq!(&calls[calls.len() - 3..], ["close 3", "close 2", "close 1"])
}
#[test]
fn identity_changed_after_read() {
    assert_eq!(trial(0, true).0, CHANGED)
}
