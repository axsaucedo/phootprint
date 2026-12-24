//! Reads a whole tree with one bulk call per folder, then charges each hard link to its first path.

use std::collections::HashSet;
use std::ffi::{CString, c_int, c_void};
use std::io;
use std::mem::{size_of, take, zeroed};
use std::os::fd::{AsRawFd, FromRawFd, IntoRawFd, OwnedFd};
use std::sync::{Condvar, Mutex};
use std::thread;

const THREADS: usize = 8;
const BUFFER: usize = 128 * 1024;

// Not in libc, from <sys/attr.h>, <sys/stat.h> and <sys/vnode.h>.
const ATTR_CMN_ERROR: u32 = 0x2000_0000;
const ATTR_CMNEXT_CLONE_REFCNT: u32 = 0x1000;
const EF_MAY_SHARE_BLOCKS: u64 = 1;
const VREG: u32 = 1;
const VDIR: u32 = 2;
const VLNK: u32 = 5;

/// A file, or a folder with the sums of what is in it. All sizes are in bytes.
#[derive(Default)]
pub struct Entry {
    /// The path as given for the starting point, the plain name below it.
    pub name: Vec<u8>,
    /// Where the content of a folder is in `Scan::folders`.
    pub folder: Option<usize>,
    pub links: u32,
    pub inode: u64,
    pub space: u64,
    pub length: u64,
    pub frees: u64,
}

#[derive(Default)]
pub struct Folder {
    pub entries: Vec<Entry>,
    device: i32,
    space: u64,
    left_out: bool,
}

pub struct Scan {
    pub top: Entry,
    pub folders: Vec<Folder>,
    /// What could not be read, by path.
    pub errors: Vec<(Vec<u8>, io::Error)>,
}

/// One record of the bulk call, in the order the kernel packs what `attributes` asks for.
#[repr(C, packed(4))]
#[derive(Clone, Copy)]
struct Record {
    len: u32,
    returned: [u32; 5],
    error: u32,
    name_offset: i32,
    name_len: u32,
    kind: u32,
    inode: u64,
    links: u32,
    space: u64,
    length: u64,
    flags: u64,
    clones: u32,
}
const NAME_AT: usize = 28;

struct Queue {
    waiting: Vec<(Vec<u8>, usize)>,
    busy: usize,
    next: usize,
}

type Errors = Vec<(Vec<u8>, io::Error)>;

/// Scans `path`. With `one_disk` folders on another device are left out.
pub fn scan(path: &[u8], one_disk: bool) -> io::Result<Scan> {
    let stat = lstat(path)?;
    let mut top = Entry {
        name: path.to_vec(),
        links: stat.st_nlink.into(),
        inode: stat.st_ino,
        space: stat.st_blocks as u64 * 512,
        length: stat.st_size as u64,
        // "At least 0" is always true. The rules for a single file come with the next phase.
        frees: 0,
        folder: None,
    };
    if stat.st_mode & libc::S_IFMT != libc::S_IFDIR {
        if !matches!(stat.st_mode & libc::S_IFMT, libc::S_IFREG | libc::S_IFLNK) {
            top.length = 0;
        }
        return Ok(Scan { top, folders: vec![], errors: vec![] });
    }
    top.folder = Some(0);
    let (mut folders, mut errors) = read_all(path, one_disk.then_some(stat.st_dev));
    errors.sort_by(|a, b| a.0.cmp(&b.0));
    add_up(&mut top, &mut folders, 0, &mut HashSet::new());
    Ok(Scan { top, folders, errors })
}

/// Reads every folder, on several threads around one stack of folders to read.
fn read_all(path: &[u8], only: Option<i32>) -> (Vec<Folder>, Errors) {
    let queue = Mutex::new(Queue { waiting: vec![(path.to_vec(), 0)], busy: 0, next: 1 });
    let wake = Condvar::new();
    let work = || {
        let (mut done, mut errors) = (Vec::new(), Vec::new());
        let mut buffer = vec![0u64; BUFFER / 8];
        let mut q = queue.lock().unwrap();
        loop {
            if let Some((path, id)) = q.waiting.pop() {
                q.busy += 1;
                drop(q);
                let mut folder = read_folder(&path, only, &mut buffer, &mut errors);
                q = queue.lock().unwrap();
                for e in folder.entries.iter_mut().filter(|e| e.folder.is_some()) {
                    e.folder = Some(q.next);
                    let next = q.next;
                    q.waiting.push((join(&path, &e.name), next));
                    q.next += 1;
                }
                q.busy -= 1;
                done.push((id, folder));
                wake.notify_all();
            } else if q.busy == 0 {
                return (done, errors);
            } else {
                q = wake.wait(q).unwrap();
            }
        }
    };
    let parts: Vec<_> = thread::scope(|s| {
        let threads: Vec<_> = (0..THREADS).map(|_| s.spawn(work)).collect();
        threads.into_iter().map(|t| t.join().unwrap()).collect()
    });
    let mut folders = Vec::new();
    folders.resize_with(queue.into_inner().unwrap().next, Folder::default);
    let mut errors = Vec::new();
    for (done, errs) in parts {
        errors.extend(errs);
        for (id, folder) in done {
            folders[id] = folder;
        }
    }
    (folders, errors)
}

/// Reads what is directly in one folder, in listing order.
fn read_folder(path: &[u8], only: Option<i32>, buffer: &mut [u64], errors: &mut Errors) -> Folder {
    let mut folder = Folder::default();
    let opened = open_folder(path);
    // The bulk call on the parent describes the folder under a mounted disk, so ask the folder itself.
    let stat = match &opened {
        Ok(fd) => stat_with(|s| unsafe { libc::fstat(fd.as_raw_fd(), s) }),
        Err(_) => lstat(path),
    };
    if let Ok(stat) = stat {
        folder.device = stat.st_dev;
        folder.space = stat.st_blocks as u64 * 512;
        if only.is_some_and(|device| device != stat.st_dev) {
            folder.left_out = true;
            return folder;
        }
    }
    let result = opened.and_then(|fd| {
        let result = read_entries(&fd, path, buffer, &mut folder.entries, errors);
        // Nothing is missed in an empty folder that cannot be searched, and du is silent about it.
        if result.is_err() && is_empty(fd) { Ok(()) } else { result }
    });
    if let Err(e) = result {
        errors.push((path.to_vec(), e));
    }
    folder
}

fn read_entries(
    fd: &OwnedFd,
    path: &[u8],
    buffer: &mut [u64],
    entries: &mut Vec<Entry>,
    errors: &mut Errors,
) -> io::Result<()> {
    let mut attributes: libc::attrlist = unsafe { zeroed() };
    attributes.bitmapcount = libc::ATTR_BIT_MAP_COUNT;
    attributes.commonattr = libc::ATTR_CMN_RETURNED_ATTRS
        | ATTR_CMN_ERROR
        | libc::ATTR_CMN_NAME
        | libc::ATTR_CMN_OBJTYPE
        | libc::ATTR_CMN_FILEID;
    // A record holds the folder group or the file group. The same three in both keep one layout.
    attributes.dirattr = libc::ATTR_DIR_LINKCOUNT | libc::ATTR_DIR_ALLOCSIZE | libc::ATTR_DIR_DATALENGTH;
    attributes.fileattr = libc::ATTR_FILE_LINKCOUNT | libc::ATTR_FILE_ALLOCSIZE | libc::ATTR_FILE_DATALENGTH;
    attributes.forkattr = libc::ATTR_CMNEXT_EXT_FLAGS | ATTR_CMNEXT_CLONE_REFCNT;
    let options = libc::FSOPT_NOFOLLOW | libc::FSOPT_PACK_INVAL_ATTRS | libc::FSOPT_ATTR_CMN_EXTENDED;
    loop {
        let count = unsafe {
            libc::getattrlistbulk(
                fd.as_raw_fd(),
                (&raw mut attributes).cast(),
                buffer.as_mut_ptr().cast(),
                size_of_val(buffer),
                options.into(),
            )
        };
        if count <= 0 {
            return if count == 0 { Ok(()) } else { Err(io::Error::last_os_error()) };
        }
        let mut at = buffer.as_ptr().cast::<u8>();
        for _ in 0..count {
            // The kernel says how long each record and name is, and both are inside the buffer.
            let (mut r, name) = unsafe {
                let r = at.cast::<Record>().read_unaligned();
                let name = at.add(NAME_AT).offset(r.name_offset as isize);
                at = at.add(r.len as usize);
                (r, std::slice::from_raw_parts(name, r.name_len as usize - 1).to_vec())
            };
            if r.returned[0] & ATTR_CMN_ERROR != 0 && r.error != 0 {
                let error = io::Error::from_raw_os_error(r.error as i32);
                // A folder that can be listed but not searched fails for every entry. Name it once.
                if r.error as i32 == libc::EACCES {
                    return Err(error);
                }
                errors.push((join(path, &name), error));
                continue;
            }
            // On a FAT disk the bulk call says 0 blocks for every file. Only stat knows better.
            if r.kind != VDIR && r.space == 0 && r.length > 0 {
                let name = CString::new(&*name)?;
                let stat = stat_with(|s| unsafe {
                    libc::fstatat(fd.as_raw_fd(), name.as_ptr(), s, libc::AT_SYMLINK_NOFOLLOW)
                });
                r.space = stat.map_or(0, |s| s.st_blocks as u64 * 512);
            }
            entries.push(Entry {
                // The number comes when the folder is queued.
                folder: (r.kind == VDIR).then_some(0),
                links: r.links,
                inode: r.inode,
                space: r.space,
                length: if matches!(r.kind, VREG | VLNK) { r.length } else { 0 },
                frees: if r.kind == VREG { private(fd, &name, &r)? } else { r.space },
                name,
            });
        }
    }
}

fn is_empty(folder: OwnedFd) -> bool {
    unsafe {
        let stream = libc::fdopendir(folder.into_raw_fd());
        if stream.is_null() {
            return false;
        }
        let mut names = 0;
        while !libc::readdir(stream).is_null() {
            names += 1;
        }
        libc::closedir(stream);
        // Only . and .. are left. None at all means the folder could not be read.
        names == 2
    }
}

/// The blocks a file shares with no other, by the three rules of ADR-001.
fn private(fd: &OwnedFd, name: &[u8], r: &Record) -> io::Result<u64> {
    if r.clones > 1 {
        return Ok(0);
    }
    if r.flags & EF_MAY_SHARE_BLOCKS == 0 {
        return Ok(r.space);
    }
    let mut attributes: libc::attrlist = unsafe { zeroed() };
    attributes.bitmapcount = libc::ATTR_BIT_MAP_COUNT;
    attributes.forkattr = libc::ATTR_CMNEXT_PRIVATESIZE;
    // The length of the answer, then the size in two halves.
    let mut answer = [0u32; 3];
    let failed = unsafe {
        libc::getattrlistat(
            fd.as_raw_fd(),
            CString::new(name)?.as_ptr(),
            (&raw mut attributes).cast(),
            answer.as_mut_ptr().cast::<c_void>(),
            size_of::<[u32; 3]>(),
            (libc::FSOPT_NOFOLLOW | libc::FSOPT_ATTR_CMN_EXTENDED).into(),
        )
    };
    // The file is counted either way, and 0 never promises too much.
    Ok(if failed != 0 { 0 } else { u64::from(answer[1]) | u64::from(answer[2]) << 32 })
}

/// Adds up a folder, depth first in listing order, so that the first path of a hard link pays as in du.
/// Says no when the folder is on another disk and is left out.
fn add_up(entry: &mut Entry, folders: &mut [Folder], device: i32, paid: &mut HashSet<(i32, u64)>) -> bool {
    let Some(id) = entry.folder else {
        if entry.links > 1 {
            entry.frees = 0;
            if !paid.insert((device, entry.inode)) {
                (entry.space, entry.length) = (0, 0);
            }
        }
        return true;
    };
    let mut folder = take(&mut folders[id]);
    (entry.space, entry.length, entry.frees) = (folder.space, 0, folder.space);
    folder.entries.retain_mut(|e| {
        let keep = add_up(e, folders, folder.device, paid);
        if keep {
            entry.space += e.space;
            entry.length += e.length;
            entry.frees += e.frees;
        }
        keep
    });
    let keep = !folder.left_out;
    folders[id] = folder;
    keep
}

pub fn join(folder: &[u8], name: &[u8]) -> Vec<u8> {
    let slash: &[u8] = if folder.ends_with(b"/") { b"" } else { b"/" };
    [folder, slash, name].concat()
}

/// Opens a folder. The system takes paths up to PATH_MAX, so a longer one is opened in steps.
fn open_folder(path: &[u8]) -> io::Result<OwnedFd> {
    let mut from: Option<OwnedFd> = None;
    let mut rest = path;
    loop {
        let longest = libc::PATH_MAX as usize - 1;
        let cut = if rest.len() > longest { rest[..longest].iter().rposition(|&b| b == b'/') } else { None };
        let step = CString::new(&rest[..cut.unwrap_or(rest.len())])?;
        let at = from.as_ref().map_or(libc::AT_FDCWD, |fd| fd.as_raw_fd());
        let fd = unsafe { libc::openat(at, step.as_ptr(), libc::O_RDONLY | libc::O_DIRECTORY | libc::O_CLOEXEC) };
        if fd < 0 {
            return Err(io::Error::last_os_error());
        }
        let fd = unsafe { OwnedFd::from_raw_fd(fd) };
        let Some(cut) = cut else { return Ok(fd) };
        from = Some(fd);
        rest = &rest[cut + 1..];
    }
}

fn lstat(path: &[u8]) -> io::Result<libc::stat> {
    let path = CString::new(path)?;
    stat_with(|s| unsafe { libc::lstat(path.as_ptr(), s) })
}

fn stat_with(call: impl Fn(*mut libc::stat) -> c_int) -> io::Result<libc::stat> {
    let mut stat = unsafe { zeroed() };
    if call(&mut stat) == 0 { Ok(stat) } else { Err(io::Error::last_os_error()) }
}
