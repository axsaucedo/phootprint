//! The screen: walks the finished scan with the keyboard, drawn with plain escape codes.

use crate::scan::{Entry, Scan, join};
use crate::{escape, human};
use std::io::{self, Write};
use std::mem::zeroed;
use std::sync::OnceLock;
use std::{panic, ptr};

// The alternate screen leaves what the terminal showed before untouched.
const OPEN: &str = "\x1b[?1049h\x1b[?25l";
const CLOSE: &str = "\x1b[?7h\x1b[?25h\x1b[?1049l";
// Wrap is off while drawing, so that the terminal cuts long names.
const START: &str = "\x1b[?7l\x1b[H\x1b[2J";
const END: &str = "\x1b[?7h";
const ESCAPE: u8 = 0x1b;
/// The bytes of an arrow key come together. A longer pause means that Escape was pressed alone.
const PAUSE: libc::suseconds_t = 50_000;

/// The terminal modes from before.
static MODES: OnceLock<libc::termios> = OnceLock::new();

enum Key {
    Up,
    Down,
    In,
    Out,
    Switch,
    Quit,
    /// Another key, or a new window size.
    Other,
    Signal(i32),
}

struct Screen<'a> {
    scan: &'a Scan,
    length: bool,
    kilobytes: bool,
    /// The folders from the start to the one in view.
    path: Vec<&'a Entry>,
    rows: Vec<&'a Entry>,
    selected: usize,
    /// The first row in view.
    first: usize,
}

/// Shows the scan until the user quits. The terminal is as before when this returns.
pub fn show(scan: &Scan, length: bool, kilobytes: bool) -> io::Result<()> {
    let mut screen = Screen { scan, length, kilobytes, path: vec![&scan.top], rows: vec![], selected: 0, first: 0 };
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
            self.draw()?;
            match key(signals)? {
                Key::Up => self.selected = self.selected.saturating_sub(1),
                Key::Down if self.selected + 1 < self.rows.len() => self.selected += 1,
                Key::In => {
                    if let Some(&entry) = self.rows.get(self.selected).filter(|e| e.folder.is_some()) {
                        self.path.push(entry);
                        self.list(None);
                    }
                }
                Key::Out if self.path.len() > 1 => {
                    let left = self.path.pop();
                    self.list(left);
                }
                Key::Switch => {
                    self.length = !self.length;
                    self.list(self.rows.get(self.selected).copied());
                }
                Key::Quit => return Ok(None),
                Key::Signal(signal) => return Ok(Some(signal)),
                Key::Down | Key::Out | Key::Other => {}
            }
        }
    }

    fn size(&self, e: &Entry) -> u64 {
        if self.length { e.length } else { e.space }
    }

    /// Lists the last folder of the path, largest first, with one entry selected.
    fn list(&mut self, selected: Option<&Entry>) {
        let folder = self.path.last().and_then(|e| e.folder);
        let mut rows: Vec<&'a Entry> = folder.iter().flat_map(|&id| &self.scan.folders[id].entries).collect();
        rows.sort_unstable_by(|a, b| self.size(b).cmp(&self.size(a)).then_with(|| a.name.cmp(&b.name)));
        self.selected = selected.and_then(|s| rows.iter().position(|e| ptr::eq(*e, s))).unwrap_or(0);
        self.first = 0;
        self.rows = rows;
    }

    fn draw(&mut self) -> io::Result<()> {
        let lines = window_lines();
        let height = lines.saturating_sub(2).max(1);
        // Scroll no further than needed, and leave no empty lines below when the window grows.
        self.first = self.first.min(self.rows.len().saturating_sub(height));
        self.first = self.first.clamp((self.selected + 1).saturating_sub(height), self.selected);

        let number = |n: u64| if self.kilobytes { n.div_ceil(1024).to_string() } else { human(n) };
        let width = if self.kilobytes { 10 } else { 5 };
        let here = self.path[self.path.len() - 1];
        let path = self.path[1..].iter().fold(self.path[0].name.clone(), |path, e| join(&path, &e.name));
        let word = if self.length { "length" } else { "space" };
        let mut sums = format!("{word} {}, frees at least {}", number(self.size(here)), number(here.frees));
        if !self.scan.errors.is_empty() {
            sums += &format!(", {} not read", self.scan.errors.len());
        }
        let mut text = vec![escape(&path), sums];
        for (i, e) in self.rows.iter().enumerate().skip(self.first).take(height) {
            let mark = if i == self.selected { '>' } else { ' ' };
            let slash = if e.folder.is_some() { "/" } else { "" };
            let (size, frees) = (number(self.size(e)), number(e.frees));
            text.push(format!("{mark} {size:>width$} {frees:>width$} {}{slash}", escape(&e.name)));
        }
        text.truncate(lines);
        // No newline after the last line, which would scroll the first one away.
        let mut out = io::stdout();
        out.write_all(format!("{START}{}{END}", text.join("\r\n")).as_bytes())?;
        out.flush()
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

/// Waits for a key or a signal.
fn key(signals: i32) -> io::Result<Key> {
    if !ready(signals, None)? {
        let mut event: libc::kevent = unsafe { zeroed() };
        check(unsafe { libc::kevent(signals, ptr::null(), 0, &mut event, 1, ptr::null()) })?;
        let signal = event.ident as i32;
        return Ok(if signal == libc::SIGWINCH { Key::Other } else { Key::Signal(signal) });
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

fn window_lines() -> usize {
    let mut size: libc::winsize = unsafe { zeroed() };
    let failed = unsafe { libc::ioctl(1, libc::TIOCGWINSZ, &mut size) };
    // Some terminals do not know their size.
    if failed != 0 || size.ws_row == 0 { 24 } else { size.ws_row.into() }
}

fn check(result: i32) -> io::Result<i32> {
    if result < 0 { Err(io::Error::last_os_error()) } else { Ok(result) }
}
