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
const KEYS: [(&str, &str); 6] =
    [("jk", "move"), ("l", "open"), ("h", "back"), ("/", "find"), ("?", "all keys"), ("q", "quit")];
const ALL_KEYS: [(&str, &str); 10] = [
    ("j k ↓ ↑", "down, up"),
    ("l →", "open, Enter"),
    ("h ←", "back, Backspace"),
    ("gg G", "first, last"),
    ("C-d C-u", "half a screen"),
    ("/", "find in names"),
    ("n N", "next, previous"),
    ("s", "space or length"),
    ("?", "all keys"),
    ("q C-c", "quit"),
];
/// The cells of one of them.
const KEY: usize = 26;
const ESCAPE: u8 = 0x1b;
/// The bytes of an arrow key come together. A longer pause means that Escape was pressed alone.
const PAUSE: libc::suseconds_t = 50_000;
/// Between two pictures of a motion.
const PICTURE: libc::suseconds_t = 16_000;
/// How long the foot says why a key did nothing.
const MOMENT: libc::suseconds_t = 1_500_000;

/// The terminal modes from before.
static MODES: OnceLock<libc::termios> = OnceLock::new();

enum Key {
    Up,
    Down,
    Right,
    Left,
    Escape,
    /// A letter, or a control character such as Enter.
    Char(char),
    Other,
    /// The terminal is gone.
    Gone,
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
    /// Half of the lines for the entries.
    half: usize,
    /// Whether the last key was a first g.
    g: bool,
    /// Whether all keys are shown.
    help: bool,
    /// What n and N look for.
    find: String,
    /// While a search is typed: the row and the search from before, for Escape.
    typing: Option<(usize, String)>,
    /// What the foot says instead of the keys.
    said: String,
}

/// Shows the scan until the user quits. The terminal is as before when this returns.
pub fn show(scan: &Scan, length: bool, kilobytes: bool) -> io::Result<()> {
    let mut screen = Screen {
        scan,
        length,
        kilobytes,
        path: vec![&scan.top],
        rows: vec![],
        selected: 0,
        first: 0,
        began: None,
        half: 1,
        g: false,
        help: false,
        find: String::new(),
        typing: None,
        said: String::new(),
    };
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
        let mut held = None;
        loop {
            let moving = self.draw()?;
            let moment = !self.said.is_empty() && self.typing.is_none();
            let key = key(signals, if moving { Some(PICTURE) } else { moment.then_some(MOMENT) }, &mut held)?;
            match key {
                Key::Nothing if moving => continue,
                Key::Nothing => {
                    self.said.clear();
                    continue;
                }
                Key::Signal(libc::SIGWINCH) => {
                    self.began = None;
                    continue;
                }
                Key::Signal(signal) => return Ok(Some(signal)),
                Key::Gone => return Ok(None),
                _ => {}
            }
            // A key does not wait: what moves goes on from where it is now.
            let part = self.part();
            for i in 0..self.rows.len() {
                self.rows[i].from = self.shown(i, part);
            }
            self.began = Some(Instant::now());
            if std::mem::take(&mut self.help) {
                continue;
            }
            // Raw mode gives Ctrl-C as a character.
            if matches!(key, Key::Char('\x03')) {
                return Ok(None);
            }
            if let Some(before) = self.typing.take() {
                self.search(&key, before);
                continue;
            }
            self.said.clear();
            let second = std::mem::replace(&mut self.g, matches!(key, Key::Char('g')));
            let last = self.rows.len().saturating_sub(1);
            match key {
                Key::Up | Key::Char('k') => self.selected = self.selected.saturating_sub(1),
                Key::Down | Key::Char('j') => self.selected = last.min(self.selected + 1),
                Key::Char('\x15') => self.selected = self.selected.saturating_sub(self.half),
                Key::Char('\x04') => self.selected = last.min(self.selected + self.half),
                Key::Char('g') if second => self.selected = 0,
                Key::Char('G') => self.selected = last,
                Key::Right | Key::Char('l' | '\r' | '\n') => {
                    if let Some(row) = self.rows.get(self.selected).filter(|r| r.entry.folder.is_some()) {
                        self.path.push(row.entry);
                        self.list(None);
                    }
                }
                Key::Left | Key::Char('h' | '\x7f' | '\x08') => {
                    if self.path.len() > 1 {
                        let left = self.path.pop();
                        self.list(left);
                    } else {
                        self.said = "nothing above this was read".into();
                    }
                }
                Key::Char('/') => {
                    self.typing = Some((self.selected, std::mem::take(&mut self.find)));
                    self.said = "/".into();
                }
                Key::Char('n' | 'N') if self.find.is_empty() => self.said = "no search yet".into(),
                Key::Char(way @ ('n' | 'N')) => {
                    // As many steps on as there are other rows is one step back.
                    let step = if way == 'n' { 1 } else { last };
                    let mut rows = (1..=self.rows.len()).map(|i| (self.selected + i * step) % self.rows.len());
                    match rows.find(|&i| self.matches(i)) {
                        Some(i) => self.selected = i,
                        None => self.said = format!("/{}   no match", self.find),
                    }
                }
                Key::Char('?') => self.help = true,
                Key::Char('s') => {
                    self.length = !self.length;
                    self.sort(self.rows.get(self.selected).map(|r| r.entry));
                }
                Key::Char('q') => return Ok(None),
                _ => {}
            }
        }
    }

    /// One key of a search that is typed. It goes to the first match, or back to where it began.
    fn search(&mut self, key: &Key, before: (usize, String)) {
        match *key {
            Key::Escape => {
                (self.selected, self.find) = before;
                return self.said.clear();
            }
            Key::Char('\r' | '\n') => {
                if self.find.is_empty() {
                    self.find = before.1;
                }
                return self.said.clear();
            }
            Key::Char('\x7f' | '\x08') => {
                self.find.pop();
            }
            Key::Char(c) if !c.is_control() => self.find.push(c),
            _ => {}
        }
        let found = (0..self.rows.len()).find(|&i| !self.find.is_empty() && self.matches(i));
        self.selected = found.unwrap_or(before.0);
        let none = if found.is_none() && !self.find.is_empty() { "   no match" } else { "" };
        self.said = format!("/{}{none}", self.find);
        self.typing = Some(before);
    }

    /// Whether the name on the screen holds the search. Case counts only with a capital in it.
    fn matches(&self, i: usize) -> bool {
        let name = escape(&self.rows[i].entry.name);
        let capital = self.find.chars().any(char::is_uppercase);
        if capital { name.contains(&self.find) } else { name.to_lowercase().contains(&self.find) }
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
        self.half = (height / 2).max(1);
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
        if lines > 1 && !framed && !self.said.is_empty() {
            p.next_line("\r\n");
            p.clear();
            p.put(CHOSEN, &self.said);
        } else if lines > 1 {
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
            if self.help {
                names = " all keys ".into();
            }
            p.next_line("\r\n");
            p.put(NEON, &format!("{names:─<columns$}").chars().take(columns).collect::<String>());
        }
        for i in (self.first..self.first + height).take(lines.saturating_sub(2)) {
            p.next_line("\r\n");
            p.ground = base;
            if self.help {
                p.clear();
                // A low window gets several in a line.
                let across = ALL_KEYS.len().div_ceil(height).min(columns / KEY).max(1);
                for (key, word) in ALL_KEYS.iter().skip((i - self.first) * across).take(across) {
                    p.ground = Some(DEEP);
                    p.put(NEON, &format!(" {key:<7} "));
                    p.ground = base;
                    p.put(NAME, &format!(" {word:<1$}", KEY - 10));
                }
                continue;
            }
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
            let said = if self.help { "any key closes this" } else { &self.said };
            let mut keys = if said.is_empty() { KEYS.to_vec() } else { vec![] };
            let cells =
                |keys: &[(&str, &str)]| keys.iter().map(|(key, word)| key.len() + word.len() + 5).sum::<usize>();
            // The first one and the last ones stay longest.
            while cells(&keys) > left {
                keys.remove(1.min(keys.len() - 1));
            }
            left -= cells(&keys);
            // The end of a long search is where one types.
            let said: String = said.chars().skip(said.chars().count().saturating_sub(left)).collect();
            left -= said.chars().count();
            p.put(CHOSEN, &said);
            for (key, word) in keys {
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

/// Waits for a key or a signal, for some microseconds or for ever. Held is a byte that came right after an Escape.
fn key(signals: i32, pause: Option<libc::suseconds_t>, held: &mut Option<u8>) -> io::Result<Key> {
    if held.is_none() && !ready(signals, pause)? {
        let mut event: libc::kevent = unsafe { zeroed() };
        let at_once: libc::timespec = unsafe { zeroed() };
        let count = check(unsafe { libc::kevent(signals, ptr::null(), 0, &mut event, 1, &at_once) })?;
        return Ok(if count == 0 { Key::Nothing } else { Key::Signal(event.ident as i32) });
    }
    let Some(byte) = held.take().map_or_else(read, |b| Ok(Some(b)))? else { return Ok(Key::Gone) };
    if byte == ESCAPE {
        *held = if ready(0, Some(PAUSE))? { read()? } else { None };
        if !matches!(held, Some(b'[' | b'O')) {
            return Ok(Key::Escape);
        }
        *held = None;
        // A sequence ends with a letter or ~, and digits may come before that.
        let mut last = Some(0);
        while last.is_some_and(|b| b < 0x40) && ready(0, Some(PAUSE))? {
            last = read()?;
        }
        return Ok(match last {
            Some(b'A') => Key::Up,
            Some(b'B') => Key::Down,
            Some(b'C') => Key::Right,
            Some(b'D') => Key::Left,
            _ => Key::Other,
        });
    }
    // The first byte of a letter outside ASCII says how many there are.
    let mut bytes = vec![byte];
    while bytes.len() < byte.leading_ones() as usize && ready(0, Some(PAUSE))? {
        let Some(byte) = read()? else { return Ok(Key::Gone) };
        bytes.push(byte);
    }
    Ok(str::from_utf8(&bytes).ok().and_then(|s| s.chars().next()).map_or(Key::Other, Key::Char))
}

/// Waits for the keyboard or another descriptor, at most some microseconds. Says whether a key is there.
fn ready(other: i32, pause: Option<libc::suseconds_t>) -> io::Result<bool> {
    // select, since poll and kqueue do not take /dev/tty on macOS.
    unsafe {
        let mut set: libc::fd_set = zeroed();
        libc::FD_SET(0, &mut set);
        libc::FD_SET(other, &mut set);
        let time = pause.unwrap_or(0);
        let mut time = libc::timeval { tv_sec: (time / 1_000_000).into(), tv_usec: time % 1_000_000 };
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
