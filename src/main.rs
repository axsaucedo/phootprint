mod json;
mod scan;
mod screen;

use scan::{Entry, Scan, join, read, scan};
use std::ffi::OsString;
use std::io::{self, IsTerminal, Write};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::process::ExitCode;

const USAGE: &str = "\
usage: disk-usage [options] [FOLDER]     FOLDER is . when left out

Lists what is in a folder, largest first: size, frees at least, path.
On a terminal: arrows, Enter and Backspace walk, s switches space and length, q ends.

  --json            the scan in the export format of ncdu, version 1.2
  -l, --length      length of the files instead of space on disk
  -x, --one-disk    stays on one disk
  -k                whole kilobytes, rounded up, instead of 1.5M
  -n N              N rows below the total, 20 when left out, 0 for all
";

struct Options {
    folder: Vec<u8>,
    json: bool,
    length: bool,
    one_disk: bool,
    kilobytes: bool,
    rows: usize,
}

struct Row {
    size: u64,
    frees: u64,
    path: Vec<u8>,
}

fn main() -> ExitCode {
    // Rust ignores SIGPIPE, and then `disk-usage | head` ends with an error.
    unsafe { libc::signal(libc::SIGPIPE, libc::SIG_DFL) };
    let Some(options) = options(std::env::args_os().skip(1)) else {
        eprint!("{USAGE}");
        return ExitCode::from(2);
    };
    let scan = match if options.json { read } else { scan }(&options.folder, options.one_disk) {
        Ok(scan) if options.json && scan.top.folder.is_none() => {
            complain(&options.folder, &io::Error::from_raw_os_error(libc::ENOTDIR));
            return ExitCode::FAILURE;
        }
        Ok(scan) => scan,
        Err(e) => {
            complain(&options.folder, &e);
            return ExitCode::FAILURE;
        }
    };
    let terminal = io::stdin().is_terminal() && io::stdout().is_terminal();
    let shown = if options.json {
        json::print(&scan)
    } else if terminal && scan.top.folder.is_some() {
        screen::show(&scan, options.length, options.kilobytes)
    } else {
        print_list(&scan, &options)
    };
    if let Err(e) = shown {
        complain(b"stdout", &e);
        return ExitCode::FAILURE;
    }
    for (path, e) in &scan.errors {
        complain(path, e);
    }
    if scan.errors.is_empty() { ExitCode::SUCCESS } else { ExitCode::FAILURE }
}

/// None when the arguments are wrong.
fn options(mut args: impl Iterator<Item = OsString>) -> Option<Options> {
    let mut o =
        Options { folder: b".".to_vec(), json: false, length: false, one_disk: false, kilobytes: false, rows: 20 };
    let mut folder = None;
    while let Some(arg) = args.next() {
        match arg.as_bytes() {
            b"--json" => o.json = true,
            b"--length" => o.length = true,
            b"--one-disk" => o.one_disk = true,
            b"-" => return None,
            [b'-', letters @ ..] => {
                for (i, letter) in letters.iter().enumerate() {
                    match letter {
                        b'l' => o.length = true,
                        b'x' => o.one_disk = true,
                        b'k' => o.kilobytes = true,
                        b'n' => {
                            // The number is the rest of the group, or the next argument.
                            let rest = &letters[i + 1..];
                            let number = if rest.is_empty() { args.next()?.into_vec() } else { rest.to_vec() };
                            o.rows = String::from_utf8(number).ok()?.parse().ok()?;
                            break;
                        }
                        _ => return None,
                    }
                }
            }
            _ if folder.is_some() => return None,
            _ => folder = Some(arg.into_vec()),
        }
    }
    o.folder = folder.unwrap_or(o.folder);
    Some(o)
}

/// One line on stderr, in the system's own words.
fn complain(path: &[u8], error: &io::Error) {
    let text = error.to_string();
    let text = text.split(" (os error").next().unwrap_or(&text);
    eprintln!("disk-usage: {}: {text}", escape(path));
}

fn print_list(scan: &Scan, options: &Options) -> io::Result<()> {
    let row = |e: &Entry, path| Row { size: if options.length { e.length } else { e.space }, frees: e.frees, path };
    let mut rows = Vec::new();
    // A stack instead of recursion: the order does not matter before the sort.
    let mut folders = vec![(scan.top.folder, scan.top.name.clone())];
    while let Some((folder, path)) = folders.pop() {
        for e in folder.iter().flat_map(|&id| &scan.folders[id].entries) {
            let path = join(&path, &e.name);
            if e.folder.is_some() {
                folders.push((e.folder, path.clone()));
            }
            rows.push(row(e, path));
        }
    }
    rows.sort_unstable_by(|a, b| b.size.cmp(&a.size).then_with(|| a.path.cmp(&b.path)));
    if options.rows > 0 {
        rows.truncate(options.rows);
    }
    let mut out = io::BufWriter::new(io::stdout().lock());
    for r in [row(&scan.top, scan.top.name.clone())].iter().chain(&rows) {
        if options.kilobytes {
            write!(out, "{}\t{}\t", r.size.div_ceil(1024), r.frees.div_ceil(1024))?;
            out.write_all(&r.path)?;
            out.write_all(b"\n")?;
        } else {
            writeln!(out, "{}\t{}\t{}", human(r.size), human(r.frees), escape(&r.path))?;
        }
    }
    out.flush()
}

/// As `gdu -h`: powers of 1,024, always rounded up, one decimal below 10.
fn human(bytes: u64) -> String {
    if bytes < 1024 {
        return bytes.to_string();
    }
    let mut unit = 1u128;
    for letter in ["K", "M", "G", "T", "P", "E"] {
        unit *= 1024;
        let tenths = (u128::from(bytes) * 10).div_ceil(unit);
        let whole = u128::from(bytes).div_ceil(unit);
        if tenths < 100 {
            return format!("{}.{}{letter}", tenths / 10, tenths % 10);
        }
        if whole < 1024 {
            return format!("{whole}{letter}");
        }
    }
    unreachable!("a u64 is below 1024 E")
}

/// A name can hold a newline or a terminal escape code, which must not reach the screen as such.
fn escape(path: &[u8]) -> String {
    let mut text = String::new();
    for c in String::from_utf8_lossy(path).chars() {
        if c.is_control() { text.extend(c.escape_unicode()) } else { text.push(c) }
    }
    text
}
