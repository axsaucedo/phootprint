mod json;
mod look;
mod scan;
mod screen;

use look::{AMBER, CHOSEN, NAME, NEON, Paint, QUIET, RED, Rgb};
use scan::{Entry, Scan, join, read, scan};
use std::ffi::OsString;
use std::io::{self, IsTerminal, Write};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::process::ExitCode;

const USAGE: &str = "\
usage: phootprint [options] [FOLDER]     FOLDER is . when left out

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
    // Rust ignores SIGPIPE, and then `phootprint | head` ends with an error.
    unsafe { libc::signal(libc::SIGPIPE, libc::SIG_DFL) };
    let options = match options(std::env::args_os().skip(1)) {
        Ok(options) => options,
        Err(mistake) => {
            if !mistake.is_empty() {
                say("✕", RED, &mistake);
            }
            usage();
            return ExitCode::from(2);
        }
    };
    let work = || if options.json { read } else { scan }(&options.folder, options.one_disk);
    let quiet = options.json || !io::stdout().is_terminal();
    let scan = match if quiet { work() } else { look::while_reading(&escape(&options.folder), work) } {
        Ok(scan) if options.json && scan.top.folder.is_none() => {
            complain("✕", RED, &options.folder, &io::Error::from_raw_os_error(libc::ENOTDIR));
            return ExitCode::FAILURE;
        }
        Ok(scan) => scan,
        Err(e) => {
            complain("✕", RED, &options.folder, &e);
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
        complain("✕", RED, b"stdout", &e);
        return ExitCode::FAILURE;
    }
    for (path, e) in &scan.errors {
        complain("▲", AMBER, path, e);
    }
    if scan.errors.is_empty() { ExitCode::SUCCESS } else { ExitCode::FAILURE }
}

/// What is wrong when the arguments are. Who asks for help made no mistake, so nothing is named then.
fn options(mut args: impl Iterator<Item = OsString>) -> Result<Options, String> {
    let mut o =
        Options { folder: b".".to_vec(), json: false, length: false, one_disk: false, kilobytes: false, rows: 20 };
    let mut folder = None;
    while let Some(arg) = args.next() {
        match arg.as_bytes() {
            b"--json" => o.json = true,
            b"--length" => o.length = true,
            b"--one-disk" => o.one_disk = true,
            b"-h" | b"--help" => return Err(String::new()),
            b"-" => return Err("- is no option".into()),
            [b'-', letters @ ..] => {
                for (i, letter) in letters.iter().enumerate() {
                    match letter {
                        b'l' => o.length = true,
                        b'x' => o.one_disk = true,
                        b'k' => o.kilobytes = true,
                        b'n' => {
                            // The number is the rest of the group, or the next argument.
                            let rest = &letters[i + 1..];
                            let next =
                                if rest.is_empty() { args.next().map(OsString::into_vec) } else { Some(rest.to_vec()) };
                            let number = escape(&next.ok_or("-n needs a number")?);
                            o.rows = number.parse().map_err(|_| format!("-n needs a number, not {number}"))?;
                            break;
                        }
                        // Of a group only the letter that is wrong. A long name, or half of a letter outside ASCII, is named whole.
                        b'-' | 128.. => return Err(format!("{} is no option", escape(arg.as_bytes()))),
                        _ => return Err(format!("{} is no option", escape(&[b'-', *letter]))),
                    }
                }
            }
            second if folder.is_some() => {
                return Err(format!("{} is a second folder, and only one can be read", escape(second)));
            }
            _ => folder = Some(arg.into_vec()),
        }
    }
    o.folder = folder.unwrap_or(o.folder);
    Ok(o)
}

fn usage() {
    if !io::stderr().is_terminal() {
        return eprint!("{USAGE}");
    }
    let mut p = Paint::new();
    for line in USAGE.lines() {
        // The options stand in a column of 20 characters.
        let (option, text) = if line.starts_with("  ") { line.split_at(20) } else { ("", line) };
        p.put(NEON, option);
        p.put(NAME, text);
        p.next_line("\n");
    }
    p.plain();
    eprint!("{}", p.text);
}

/// One line on stderr. The system's own words say what is wrong, and a terminal gets it with a mark and in colour.
fn complain(mark: &str, colour: Rgb, path: &[u8], error: &io::Error) {
    let text = error.to_string();
    let text = text.split(" (os error").next().unwrap_or(&text);
    say(mark, colour, &format!("{}: {text}", escape(path)));
}

fn say(mark: &str, colour: Rgb, text: &str) {
    let mut line = format!("phootprint: {text}");
    if io::stderr().is_terminal() {
        let mut p = Paint::new();
        p.put(colour, &format!("{mark} {line}"));
        p.plain();
        line = p.text;
    }
    // One write, or a row of the list can come between the line and its end.
    line.push('\n');
    eprint!("{line}");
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
    let mut total = true;
    let mut paint = io::stdout().is_terminal().then(Paint::new);
    for r in [row(&scan.top, scan.top.name.clone())].iter().chain(&rows) {
        let (size, frees) = if options.kilobytes {
            (r.size.div_ceil(1024).to_string(), r.frees.div_ceil(1024).to_string())
        } else {
            (human(r.size), human(r.frees))
        };
        // Only a pipe with -k gets the path raw, as from `du -k`. A terminal would obey what is in it.
        let path = if options.kilobytes && paint.is_none() { r.path.clone() } else { escape(&r.path).into_bytes() };
        if let Some(p) = &mut paint {
            p.put(CHOSEN, &size);
            p.put(QUIET, &format!("\t{frees}\t"));
            p.put(if total { NEON } else { NAME }, &String::from_utf8_lossy(&path));
            p.next_line("\n");
            total = false;
        } else {
            write!(out, "{size}\t{frees}\t")?;
            out.write_all(&path)?;
            out.write_all(b"\n")?;
        }
    }
    if let Some(mut p) = paint {
        p.plain();
        out.write_all(p.text.as_bytes())?;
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
