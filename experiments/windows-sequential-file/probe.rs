//! Synthetic sequential NTFS file probe. The caller supplies admitted absolute spellings.
#![cfg_attr(not(test), no_std)]
use core::{
    ffi::c_void,
    mem::{size_of, zeroed},
    ptr, slice,
};

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { abort() }
}
extern "C" {
    fn abort() -> !;
}

type H = *mut c_void;
type Result<T> = core::result::Result<T, i64>;
type Body = unsafe extern "C" fn(H, i64, *mut i64) -> i64;
type Equal = unsafe extern "C" fn(*const u16, usize, *const u16, usize) -> i32;

#[cfg_attr(windows, link(name = "kernel32"))]
extern "system" {
    fn CreateFileW(p: *const u16, a: u32, s: u32, sa: H, d: u32, f: u32, t: H) -> H;
    fn CloseHandle(h: H) -> i32;
    fn GetLastError() -> u32;
    fn GetVolumeInformationByHandleW(
        h: H,
        v: *mut u16,
        l: u32,
        s: *mut u32,
        m: *mut u32,
        f: *mut u32,
        n: *mut u16,
        nl: u32,
    ) -> i32;
    fn GetDriveTypeW(p: *const u16) -> u32;
    fn GetFileInformationByHandleEx(h: H, k: i32, p: H, l: u32) -> i32;
    fn GetFinalPathNameByHandleW(h: H, p: *mut u16, l: u32, f: u32) -> u32;
}

#[repr(C)]
#[derive(Clone, Copy, Default, PartialEq)]
pub struct Id {
    volume: u64,
    identifier: [u8; 16],
}
#[repr(C)]
struct Tag {
    attrs: u32,
    tag: u32,
}
#[repr(C)]
struct Standard {
    allocation: i64,
    size: i64,
    links: u32,
    deleted: u8,
    dir: u8,
}
#[repr(C)]
struct Basic {
    creation: i64,
    access: i64,
    write: i64,
    change: i64,
    attrs: u32,
}
#[repr(C)]
#[derive(Clone, Copy, Default, PartialEq)]
pub struct State {
    id: Id,
    created: i64,
    write: i64,
    change: i64,
    size: i64,
    links: u32,
    directory: u8,
    symlink: u8,
}
#[repr(C)]
pub struct Name {
    p: *const u16,
    len: usize,
}
const NTFS: i64 = -1;
const REPARSE: i64 = -2;
const FINAL: i64 = -3;
const PARENT: i64 = -4;
const CHANGED: i64 = -5;
const LIMIT: i64 = -6;
const INVALID_INPUT: i64 = -8;

unsafe fn native_error() -> i64 {
    GetLastError() as i64
}
unsafe fn query<T>(h: H, k: i32) -> Result<T> {
    let mut value: T = zeroed();
    if GetFileInformationByHandleEx(h, k, (&mut value as *mut T).cast(), size_of::<T>() as u32) == 0
    {
        Err(native_error())
    } else {
        Ok(value)
    }
}
unsafe fn check_final(h: H, p: &Name, equal: Equal) -> Result<()> {
    let mut small = [0u16; 260];
    let n = GetFinalPathNameByHandleW(h, small.as_mut_ptr(), 260, 0) as usize;
    if n >= 260 {
        return check_long_final(h, p, equal);
    }
    compare_final(&small, n, p, equal)
}
#[inline(never)]
unsafe fn check_long_final(h: H, p: &Name, equal: Equal) -> Result<()> {
    let mut large = [0u16; 32768];
    let n = GetFinalPathNameByHandleW(h, large.as_mut_ptr(), 32768, 0) as usize;
    compare_final(&large, n, p, equal)
}
unsafe fn compare_final(buf: &[u16], n: usize, p: &Name, equal: Equal) -> Result<()> {
    if n < 4 || n >= buf.len() || buf[..4] != [92, 92, 63, 92] {
        return Err(FINAL);
    }
    let actual = &buf[4..n];
    let expected = slice::from_raw_parts(p.p, p.len);
    if actual == expected {
        return Ok(());
    }
    if equal(actual.as_ptr(), actual.len(), p.p, p.len) == 1 {
        Ok(())
    } else {
        Err(FINAL)
    }
}
unsafe fn state(h: H, name: &Name, drive: *const u16, opaque: bool, equal: Equal) -> Result<State> {
    let mut fs = [0u16; 32];
    if GetVolumeInformationByHandleW(
        h,
        ptr::null_mut(),
        0,
        ptr::null_mut(),
        ptr::null_mut(),
        ptr::null_mut(),
        fs.as_mut_ptr(),
        32,
    ) == 0
    {
        return Err(native_error());
    }
    if fs[..5] != [78, 84, 70, 83, 0] || GetDriveTypeW(drive) != 3 {
        return Err(NTFS);
    }
    let t: Tag = query(h, 9)?;
    let id: Id = query(h, 18)?;
    let s: Standard = query(h, 1)?;
    let b: Basic = query(h, 0)?;
    let reparse = t.attrs & 0x400 != 0;
    if s.deleted != 0
        || t.attrs != b.attrs
        || if reparse {
            !opaque || t.tag != 0xa000000c
        } else {
            t.tag != 0
        }
    {
        return Err(REPARSE);
    }
    check_final(h, name, equal)?;
    Ok(State {
        id,
        created: b.creation,
        write: b.write,
        change: b.change,
        size: s.size,
        links: s.links,
        directory: s.dir,
        symlink: reparse as u8,
    })
}
unsafe fn opened<T>(
    name: &Name,
    access: u32,
    share: u32,
    body: impl FnOnce(H) -> Result<T>,
) -> Result<T> {
    let h = CreateFileW(
        name.p,
        access,
        share,
        ptr::null_mut(),
        3,
        0x02200000,
        ptr::null_mut(),
    );
    if h as isize == -1 {
        return Err(native_error());
    }
    let result = body(h);
    if CloseHandle(h) == 0 {
        Err(native_error())
    } else {
        result
    }
}
unsafe fn chain<T, F: FnOnce() -> Result<T>>(
    anc: &[Name],
    drive: *const u16,
    equal: Equal,
    f: F,
) -> Result<T> {
    match anc.split_first() {
        None => f(),
        Some((parent, tail)) => opened(parent, 0x20080, 3, |h| {
            if state(h, parent, drive, false, equal)?.directory == 0 {
                return Err(PARENT);
            }
            chain(tail, drive, equal, f)
        }),
    }
}
unsafe fn leaf<T>(
    anc: &[Name],
    name: &Name,
    read: bool,
    equal: Equal,
    f: impl FnOnce(H, State) -> Result<T>,
) -> Result<T> {
    let drive = anc.first().ok_or(INVALID_INPUT)?.p;
    chain(anc, drive, equal, || {
        opened(name, if read { 0x80000080 } else { 0x80 }, 1, |h| {
            let before = state(h, name, drive, !read, equal)?;
            let result = f(h, before)?;
            if state(h, name, drive, !read, equal)? != before {
                return Err(CHANGED);
            }
            Ok(result)
        })
    })
}
/// Safety: each name points to a live NUL-terminated UTF-16 buffer of len+1 units.
/// The output and callbacks must remain valid throughout the call. This probe only accepts
/// admitted DOS paths supplied by the synthetic harness on Windows x64.
/// The Python body callback uses the product's duplicate-handle CRT reader and hash implementation.
#[no_mangle]
pub unsafe extern "C" fn probe(
    names: *const Name,
    count: usize,
    limit: i64,
    body: Body,
    equal: Equal,
    out: *mut State,
) -> i64 {
    if names.is_null() || out.is_null() || !(2..=126).contains(&count) {
        return INVALID_INPUT;
    }
    let paths = slice::from_raw_parts(names, count);
    let Some((name, anc)) = paths.split_last() else {
        return INVALID_INPUT;
    };
    let result = leaf(anc, name, false, equal, |_, outer| {
        if outer.directory != 0 || outer.symlink != 0 || outer.size > limit {
            return Err(LIMIT);
        }
        let used = leaf(anc, name, true, equal, |h, inner| {
            if inner != outer {
                return Err(CHANGED);
            }
            let mut used = 0;
            let rc = body(h, outer.size, &mut used);
            if rc != 0 {
                return Err(rc);
            }
            Ok(used)
        })?;
        if used != outer.size {
            return Err(CHANGED);
        }
        Ok(outer)
    });
    match result {
        Ok(info) => {
            out.write(info);
            0
        }
        Err(rc) => rc,
    }
}

#[cfg(all(test, not(windows)))]
mod mock;
