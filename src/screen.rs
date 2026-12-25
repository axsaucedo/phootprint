//! The screen: walks the finished scan with the keyboard, drawn with plain escape codes.

use crate::look::{AMBER, CHOSEN, DEEP, MOVE, NAME, NEON, PICKED, Paint, QUIET, ease, mix};
use crate::scan::{Entry, Scan, join};
use crate::{escape, human};
use std::io::{self, Write};
use std::mem::zeroed;
use std::sync::OnceLock;
use std::time::Instant;
use std::{panic, ptr};

// The alternate screen leaves what the terminal showed before untouched.
const OPEN: &str = "\x1b[?1049h\x1b[?25l";
const CLOSE: &str = "\x1b[0m\x1b[?2026l\x1b[?7h\x1b[?25h\x1b[?1049l";
// The terminal shows a redraw at once and whole. Wrap is off, so that it cuts long names.
const START: &str = "\x1b[?2026h\x1b[?7l\x1b[H";
const END: &str = "\x1b[?7h\x1b[?2026l";
const KEYS: [(&str, &str); 5] = [("↑↓", "move"), ("→", "open"), ("←", "back"), ("s", "length"), ("q", "quit")];
const ESCAPE: u8 = 0x1b;
/// The bytes of an arrow key come together. A longer pause means that Escape was pressed alone.
const PAUSE: libc::suseconds_t = 50_000;
/// Between two pictures of a motion.
const PICTURE: libc::suseconds_t = 16_000;

/// The terminal modes from before.
static MODES: OnceLock<libc::termios> = OnceLock::new();

enum Key {
    Up,
    Down,
    In,
    Out,
    Switch,
    Quit,
    Other,
    Signal(i32),
    /// Nothing came, so the motion goes on.
    Nothing,
}

struct Row<'a> {
    entry: &'a Entry,
    /// The share of the folder that the bar shows and how much of a selection's ground there is, both 0 to 1.
    /// This is what the screen showed when the last motion began.
    from: (f64, f64),
}

struct Screen<'a> {
    scan: &'a Scan,
    length: bool,
    kilobytes: bool,
    /// The folders from the start to the one in view.
    path: Vec<&'a Entry>,
    rows: Vec<Row<'a>>,
    selected: usize,
    /// The first row in view.
    first: usize,
    /// When the last motion began. None when all is in its place.
    began: Option<Instant>,
}

/// Shows the scan until the user quits. The terminal is as before when this returns.
pub fn show(scan: &Scan, length: bool, kilobytes: bool) -> io::Result<()> {
    let mut screen =
        Screen { scan, length, kilobytes, path: vec![&scan.top], rows: vec![], selected: 0, first: 0, began: None };
    screen.list(None);
    let result = open().and_then(|signals| screen.run(signals));
    close();
    if let Some(signal) = result? {
        // End the way the sender expects, now that the terminal is restored.
        unsafe { libc::raise(signal) };
    }
    Ok(())
}

impl<'a> Screen<'a> {
    /// Gives the signal that ended it, if one did.
    fn run(&mut self, signals: i32) -> io::Result<Option<i32>> {
        loop {
            let moving = self.draw()?;
            let key = key(signals, moving.then_some(PICTURE))?;
            if !matches!(key, Key::Nothing) {
                // A key does not wait: what moves goes on from where it is now.
                let part = self.part();
                for i in 0..self.rows.len() {
                    self.rows[i].from = self.shown(i, part);
                }
                self.began = Some(Instant::now());
            }
            match key {
                Key::Up => self.selected = self.selected.saturating_sub(1),
                Key::Down if self.selected + 1 < self.rows.len() => self.selected += 1,
                Key::In => {
                    if let Some(row) = self.rows.get(self.selected).filter(|r| r.entry.folder.is_some()) {
                        self.path.push(row.entry);
                        self.list(None);
                    }
                }
                Key::Out if self.path.len() > 1 => {
                    let left = self.path.pop();
                    self.list(left);
                }
                Key::Switch => {
                    self.length = !self.length;
                    self.sort(self.rows.get(self.selected).map(|r| r.entry));
                }
                Key::Quit => return Ok(None),
                Key::Signal(libc::SIGWINCH) => self.began = None,
                Key::Signal(signal) => return Ok(Some(signal)),
                Key::Down | Key::Out | Key::Other | Key::Nothing => {}
            }
        }
    }

    fn size(&self, e: &Entry) -> u64 {
        if self.length { e.length } else { e.space }
    }

    /// Lists the last folder of the path with one entry selected. Its bars grow from nothing.
    fn list(&mut self, selected: Option<&Entry>) {
        let folder = self.path.last().and_then(|e| e.folder);
        let entries = folder.iter().flat_map(|&id| &self.scan.folders[id].entries);
        self.rows = entries.map(|entry| Row { entry, from: (0.0, 0.0) }).collect();
        self.began = Some(Instant::now());
        self.sort(selected);
    }

    /// Largest first.
    fn sort(&mut self, selected: Option<&Entry>) {
        let mut rows = std::mem::take(&mut self.rows);
        rows.sort_unstable_by(|a, b| {
            self.size(b.entry).cmp(&self.size(a.entry)).then_with(|| a.entry.name.cmp(&b.entry.name))
        });
        self.selected = selected.and_then(|s| rows.iter().position(|r| ptr::eq(r.entry, s))).unwrap_or(0);
        self.first = 0;
        self.rows = rows;
    }

    /// How much of its way everything has moved.
    fn part(&self) -> f64 {
        self.began.map_or(1.0, |t| ease(t.elapsed().as_secs_f64() / MOVE.as_secs_f64()))
    }

    /// Where the bar and the ground of a row are on their way.
    fn shown(&self, i: usize, part: f64) -> (f64, f64) {
        let (row, end) = (&self.rows[i], self.end(i));
        let way = |from: f64, to: f64| if part == 1.0 { to } else { from + (to - from) * part };
        (way(row.from.0, end.0), way(row.from.1, end.1))
    }

    fn end(&self, i: usize) -> (f64, f64) {
        let all = self.size(self.path[self.path.len() - 1]).max(1);
        (self.size(self.rows[i].entry) as f64 / all as f64, if i == self.selected { 1.0 } else { 0.0 })
    }

    /// Draws the whole screen. Says whether something still moves.
    fn draw(&mut self) -> io::Result<bool> {
        let (lines, columns) = window();
        // A low window keeps its lines for the entries.
        let framed = lines >= 8;
        let height = lines.saturating_sub(if framed { 4 } else { 2 }).max(1);
        // Scroll no further than needed, and leave no empty lines below when the window grows.
        self.first = self.first.min(self.rows.len().saturating_sub(height));
        self.first = self.first.clamp((self.selected + 1).saturating_sub(height), self.selected);
        let in_view = self.first..self.rows.len().min(self.first + height);
        let part = self.part();
        if part == 1.0 || in_view.clone().all(|i| self.rows[i].from == self.end(i)) {
            self.began = None;
        }

        let number = |n: u64| if self.kilobytes { n.div_ceil(1024).to_string() } else { human(n) };
        let width = if self.kilobytes { 10 } else { 5 };
        let bar = if columns < 60 { 0 } else { (columns / 5).min(32) };
        let mut p = Paint::new();
        let base = p.base();
        p.ground = base;

        let here = self.path[self.path.len() - 1];
        let path = self.path[1..].iter().fold(self.path[0].name.clone(), |path, e| join(&path, &e.name));
        p.clear();
        p.put(NEON, &escape(&path));
        if lines > 1 {
            p.next_line("\r\n");
            p.clear();
            p.put(QUIET, if self.length { "length " } else { "space " });
            p.put(CHOSEN, &number(self.size(here)));
            p.put(QUIET, ", frees at least ");
            p.put(CHOSEN, &number(here.frees));
            if !self.scan.errors.is_empty() {
                p.put(QUIET, ", ");
                p.put(AMBER, &format!("▲ {} not read", self.scan.errors.len()));
            }
        }
        if framed {
            let mut names = format!("{0:─>1$} {2:─>3$} ─", " size", width + 2, " at least", width.max(8) + 2);
            names += &if bar > 0 { format!("┬{:─<bar$}┬─ name ", " share ") } else { " name ".into() };
            p.next_line("\r\n");
            p.put(NEON, &format!("{names:─<columns$}").chars().take(columns).collect::<String>());
        }
        for i in (self.first..self.first + height).take(lines.saturating_sub(2)) {
            p.next_line("\r\n");
            p.ground = base;
            let Some(row) = self.rows.get(i) else {
                p.clear();
                continue;
            };
            let (share, light) = self.shown(i, part);
            if light > 0.0 {
                p.ground = Some(mix(base.unwrap_or((0, 0, 0)), PICKED, light));
            }
            let selected = i == self.selected;
            let ink = |colour| if selected { CHOSEN } else { colour };
            p.put(NEON, if selected { "▌" } else { " " });
            p.put(ink(NAME), &format!(" {:>width$}", number(self.size(row.entry))));
            p.put(ink(QUIET), &format!("   {:>1$}", number(row.entry.frees), width.max(8)));
            if bar > 0 {
                p.put(DEEP, "  │");
                let eighths = (share * bar as f64 * 8.0).round() as usize;
                let mut text = "█".repeat(eighths / 8);
                text += ["", "▏", "▎", "▍", "▌", "▋", "▊", "▉"][eighths % 8];
                p.put(NEON, &format!("{text:<bar$}"));
                p.put(DEEP, "│  ");
            } else {
                p.put(NAME, "   ");
            }
            p.clear();
            let slash = if row.entry.folder.is_some() { "/" } else { "" };
            p.put(ink(NAME), &format!("{}{slash}", escape(&row.entry.name)));
        }
        if framed {
            p.next_line("\r\n");
            p.ground = base;
            p.clear();
            let place = format!("{}/{}", (self.selected + 1).min(self.rows.len()), self.rows.len());
            let mut left = columns.saturating_sub(place.len());
            for (key, word) in KEYS {
                let word = if key == "s" && self.length { "space" } else { word };
                let cells = key.chars().count() + word.len() + 5;
                if cells > left {
                    break;
                }
                left -= cells;
                p.ground = Some(DEEP);
                p.put(NEON, &format!(" {key} "));
                p.ground = base;
                p.put(QUIET, &format!(" {word}  "));
            }
            p.put(QUIET, &format!("{:left$}{place}", ""));
        }
        p.plain();
        // One write, and no newline after the last line, which would scroll the first one away.
        let mut out = io::stdout();
        out.write_all(format!("{START}{}{END}", p.text).as_bytes())?;
        out.flush()?;
        Ok(self.began.is_some())
    }
}

/// Prepares the terminal. Gives a queue that tells of signals.
fn open() -> io::Result<i32> {
    let mut modes: libc::termios = unsafe { zeroed() };
    check(unsafe { libc::tcgetattr(0, &mut modes) })?;
    MODES.get_or_init(|| modes);
    // A queue needs no handler, and no signal is lost between two reads.
    let queue = check(unsafe { libc::kqueue() })?;
    for signal in [libc::SIGWINCH, libc::SIGTERM, libc::SIGINT] {
        let mut event: libc::kevent = unsafe { zeroed() };
        event.ident = signal as usize;
        event.filter = libc::EVFILT_SIGNAL;
        event.flags = libc::EV_ADD;
        check(unsafe { libc::kevent(queue, &event, 1, ptr::null_mut(), 0, ptr::null()) })?;
        // The queue still hears an ignored signal, and it no longer ends the program at once.
        unsafe { libc::signal(signal, libc::SIG_IGN) };
    }
    // The message of a panic must come after the alternate screen, or it is lost with it.
    let report = panic::take_hook();
    panic::set_hook(Box::new(move |info| {
        close();
        report(info);
    }));
    unsafe { libc::cfmakeraw(&mut modes) };
    check(unsafe { libc::tcsetattr(0, libc::TCSANOW, &modes) })?;
    io::stdout().write_all(OPEN.as_bytes())?;
    Ok(queue)
}

fn close() {
    for signal in [libc::SIGTERM, libc::SIGINT] {
        unsafe { libc::signal(signal, libc::SIG_DFL) };
    }
    if let Some(modes) = MODES.get() {
        // Without the flush macOS adds PENDIN to the modes. The flush waits until all output is read, so it comes
        // before the last output.
        unsafe { libc::tcsetattr(0, libc::TCSAFLUSH, modes) };
    }
    let mut out = io::stdout();
    // Nothing better can be done when the terminal is gone.
    let _ = out.write_all(CLOSE.as_bytes()).and_then(|()| out.flush());
}

/// Waits for a key or a signal, for some microseconds or for ever.
fn key(signals: i32, pause: Option<libc::suseconds_t>) -> io::Result<Key> {
    if !ready(signals, pause)? {
        let mut event: libc::kevent = unsafe { zeroed() };
        let at_once: libc::timespec = unsafe { zeroed() };
        let count = check(unsafe { libc::kevent(signals, ptr::null(), 0, &mut event, 1, &at_once) })?;
        return Ok(if count == 0 { Key::Nothing } else { Key::Signal(event.ident as i32) });
    }
    let mut byte = read()?;
    while byte == Some(ESCAPE) {
        if !ready(0, Some(PAUSE))? {
            return Ok(Key::Other);
        }
        byte = read()?;
        if let Some(b'[' | b'O') = byte {
            // A sequence ends with a letter or ~, and digits may come before that.
            let mut last = Some(0);
            while last.is_some_and(|b| b < 0x40) && ready(0, Some(PAUSE))? {
                last = read()?;
            }
            return Ok(match last {
                Some(b'A') => Key::Up,
                Some(b'B') => Key::Down,
                Some(b'C') => Key::In,
                Some(b'D') => Key::Out,
                _ => Key::Other,
            });
        }
    }
    Ok(match byte {
        Some(b'\r' | b'\n') => Key::In,
        Some(0x7f | 0x08) => Key::Out,
        Some(b's') => Key::Switch,
        // Raw mode gives Ctrl-C as a byte. No byte at all means that the terminal is gone.
        Some(b'q' | 0x03) | None => Key::Quit,
        Some(_) => Key::Other,
    })
}

/// Waits for the keyboard or another descriptor, at most some microseconds. Says whether a key is there.
fn ready(other: i32, pause: Option<libc::suseconds_t>) -> io::Result<bool> {
    // select, since poll and kqueue do not take /dev/tty on macOS.
    unsafe {
        let mut set: libc::fd_set = zeroed();
        libc::FD_SET(0, &mut set);
        libc::FD_SET(other, &mut set);
        let mut time = libc::timeval { tv_sec: 0, tv_usec: pause.unwrap_or(0) };
        let time = if pause.is_some() { &raw mut time } else { ptr::null_mut() };
        check(libc::select(other + 1, &mut set, ptr::null_mut(), ptr::null_mut(), time))?;
        Ok(libc::FD_ISSET(0, &set))
    }
}

/// One byte from the keyboard, unbuffered, so that select knows of all that is left.
fn read() -> io::Result<Option<u8>> {
    let mut byte = 0u8;
    let count = check(unsafe { libc::read(0, (&raw mut byte).cast(), 1) } as i32)?;
    Ok((count == 1).then_some(byte))
}

/// Lines and columns.
fn window() -> (usize, usize) {
    let mut size: libc::winsize = unsafe { zeroed() };
    let failed = unsafe { libc::ioctl(1, libc::TIOCGWINSZ, &mut size) };
    // Some terminals do not know their size.
    if failed != 0 || size.ws_row == 0 { (24, 80) } else { (size.ws_row.into(), size.ws_col.into()) }
}

fn check(result: i32) -> io::Result<i32> {
    if result < 0 { Err(io::Error::last_os_error()) } else { Ok(result) }
}
