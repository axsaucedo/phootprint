//! The look of phactory: its colours, how they turn, and the curve of what moves. ADR-002 has the numbers.

use std::io::{self, Write};
use std::sync::mpsc::{RecvTimeoutError, channel};
use std::thread;
use std::time::Duration;

pub type Rgb = (u8, u8, u8);

/// What glows, and the ground behind it. The shader of phactory finds exactly these two.
pub const NEON: Rgb = (184, 44, 255);
pub const DEEP: Rgb = (55, 13, 77);
pub const GROUND: Rgb = (13, 2, 20);
pub const PICKED: Rgb = (50, 34, 77);
pub const CHOSEN: Rgb = (230, 230, 230);
pub const NAME: Rgb = (176, 176, 186);
pub const QUIET: Rgb = (150, 150, 150);
pub const AMBER: Rgb = (255, 176, 32);
pub const RED: Rgb = (255, 92, 108);

const TURN: [Rgb; 3] = [(168, 112, 255), (0, 176, 255), (255, 94, 135)];
const SPAN: usize = 56;
/// How long anything takes to get to its new place.
pub const MOVE: Duration = Duration::from_millis(200);

pub fn mix(a: Rgb, b: Rgb, part: f64) -> Rgb {
    let m = |a: u8, b: u8| (f64::from(a) + (f64::from(b) - f64::from(a)) * part).round() as u8;
    (m(a.0, b.0), m(a.1, b.1), m(a.2, b.2))
}

/// How far something has moved after a part of its time: fast, then settling.
pub fn ease(part: f64) -> f64 {
    1.0 - (1.0 - part.min(1.0)).powi(4)
}

/// Text with colours. Without the shader of phactory neon gets the turning colour of its place.
pub struct Paint {
    pub text: String,
    /// What the next characters stand on. None is the terminal's own ground.
    pub ground: Option<Rgb>,
    shader: bool,
    x: usize,
    y: usize,
    /// The colours the terminal has now.
    now: (Option<Rgb>, Option<Rgb>),
}

impl Paint {
    pub fn new() -> Paint {
        let shader = std::env::var_os("PH_PANE").is_some();
        Paint { text: String::new(), ground: None, shader, x: 0, y: 0, now: (None, None) }
    }

    /// The ground of the whole screen. In a pane of phactory it is the pane's own.
    pub fn base(&self) -> Option<Rgb> {
        (!self.shader).then_some(GROUND)
    }

    pub fn put(&mut self, colour: Rgb, text: &str) {
        for c in text.chars() {
            self.stand();
            let colour = Some(self.shown(colour));
            if c != ' ' && self.now.0 != colour {
                self.now.0 = colour;
                self.code(38, colour);
            }
            self.text.push(c);
            self.x += 1;
        }
    }

    /// Clears the rest of the line. It comes before a name, since after a cut one it takes the last letter.
    pub fn clear(&mut self) {
        self.stand();
        self.text += "\x1b[K";
    }

    pub fn next_line(&mut self, end: &str) {
        self.text += end;
        (self.x, self.y) = (0, self.y + 1);
    }

    /// The terminal's own colours again.
    pub fn plain(&mut self) {
        self.text += "\x1b[0m";
        self.now = (None, None);
    }

    fn stand(&mut self) {
        let ground = self.ground.map(|g| self.shown(g));
        if self.now.1 != ground {
            self.now.1 = ground;
            self.code(48, ground);
        }
    }

    fn code(&mut self, kind: u8, colour: Option<Rgb>) {
        self.text += &match colour {
            Some((r, g, b)) => format!("\x1b[{kind};2;{r};{g};{b}m"),
            None => format!("\x1b[{}m", kind + 1),
        };
    }

    fn shown(&self, colour: Rgb) -> Rgb {
        if self.shader || (colour != NEON && colour != DEEP) {
            return colour;
        }
        let place = ((self.x + self.y) % SPAN) as f64 / SPAN as f64 * 3.0;
        let (i, u) = (place as usize, place.fract());
        let turned = mix(TURN[i], TURN[(i + 1) % 3], u * u * (3.0 - 2.0 * u));
        // The deep one is neon at 0.3, in phactory too.
        if colour == DEEP { mix((0, 0, 0), turned, 0.3) } else { turned }
    }
}

/// Does the work, and says on the terminal what is read when that takes long.
pub fn while_reading<T>(path: &str, work: impl FnOnce() -> T) -> T {
    let (done, wait) = channel::<()>();
    thread::scope(|s| {
        s.spawn(move || {
            let mut said = false;
            for mark in ["◐", "◓", "◑", "◒"].iter().cycle() {
                if wait.recv_timeout(MOVE) != Err(RecvTimeoutError::Timeout) {
                    break;
                }
                let mut p = Paint::new();
                p.put(NEON, mark);
                p.put(QUIET, " reading ");
                p.put(NAME, path);
                p.plain();
                // Wrap is off, or a long path takes several lines and only the last can be taken away.
                say(&format!("\r\x1b[?7l{}\x1b[?7h", p.text));
                said = true;
            }
            if said {
                say("\r\x1b[K");
            }
        });
        let result = work();
        drop(done);
        result
    })
}

/// One write to the terminal. Nothing better can be done when it is gone.
fn say(text: &str) {
    let mut out = io::stdout();
    let _ = out.write_all(text.as_bytes()).and_then(|()| out.flush());
}
