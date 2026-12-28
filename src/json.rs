//! Prints a scan in the export format of ncdu, version 1.2: https://dev.yorhel.nl/ncdu/jsonfmt

use crate::scan::{Entry, Scan};
use std::ffi::OsStr;
use std::io::{self, Write};
use std::os::unix::ffi::OsStrExt;
use std::path::{PathBuf, absolute};
use std::time::{SystemTime, UNIX_EPOCH};

/// The scan holds each entry's own numbers, as `scan::read` leaves them.
pub fn print(scan: &Scan) -> io::Result<()> {
    let mut out = io::BufWriter::new(io::stdout().lock());
    let now = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs());
    let version = env!("CARGO_PKG_VERSION");
    write!(out, r#"[1,2,{{"progname":"phootprint","progver":"{version}","timestamp":{now}}}"#)?;
    // Collected again from its parts, the path loses its last slash.
    let path: PathBuf = absolute(OsStr::from_bytes(&scan.top.name))?.components().collect();
    item(&mut out, scan, &scan.top, path.as_os_str().as_bytes(), 0)?;
    writeln!(out, "]")?;
    out.flush()
}

fn item(out: &mut impl Write, scan: &Scan, e: &Entry, name: &[u8], parent_device: i32) -> io::Result<()> {
    let folder = e.folder.map(|id| &scan.folders[id]);
    if folder.is_some_and(|f| f.left_out) {
        return Ok(());
    }
    let (inode, length, space) = folder.map_or((e.inode, e.length, e.space), |f| (f.inode, f.length, f.space));
    write!(out, ",\n{}{{\"name\":", if folder.is_some() { "[" } else { "" })?;
    string(out, name)?;
    write!(out, r#","asize":{length},"dsize":{space},"ino":{inode}"#)?;
    let Some(folder) = folder else {
        if e.links > 1 {
            write!(out, r#","nlink":{}"#, e.links)?;
        }
        return write!(out, "{}}}", if e.regular { "" } else { r#","notreg":true"# });
    };
    if folder.device != parent_device {
        write!(out, r#","dev":{}"#, folder.device as u32)?;
    }
    write!(out, "{}}}", if folder.unread { r#","read_error":true"# } else { "" })?;
    for e in &folder.entries {
        item(out, scan, e, &e.name, folder.device)?;
    }
    write!(out, "]")
}

fn string(out: &mut impl Write, text: &[u8]) -> io::Result<()> {
    write!(out, "\"")?;
    for c in String::from_utf8_lossy(text).chars() {
        match c {
            '"' | '\\' => write!(out, "\\{c}")?,
            c if c < ' ' => write!(out, "\\u{:04x}", c as u32)?,
            c => write!(out, "{c}")?,
        }
    }
    write!(out, "\"")
}
