//! Shows one label or panel inside a terminal and repaints it only when it changed.

use super::display::{Canvas, Display};
use super::glow::Rgb;
use super::label::{Age, BACKGROUND, Banner};
use super::layout::{Align, Area, label_x};
use super::panel::Panel;
use super::xlib::Window;

pub const OPACITY: f64 = 0.92;
pub const PAD_X: i32 = 10;
pub const PAD_Y: i32 = 3;
pub const TEXT_COLOR: Rgb = [232, 236, 244];
const UNPUSHED_COLOR: Rgb = [94, 234, 174];
const BEHIND_COLOR: Rgb = [255, 184, 92];
const CYCLE_COLOR: Rgb = [0x9b, 0x59, 0xf0];
const PREFERRED_COLOR: Rgb = [0x38, 0xd6, 0xc6];
/// Space for the workflow bar above the text.
const BAR_SPACE: i32 = BAR_HEIGHT + 5;
const BAR_HEIGHT: i32 = 19;
const PANEL_WIDTH: i32 = 280;
/// Labels are painted again this often, in case a repaint was lost.
const REDRAW_SECONDS: f64 = 1.0;

/// What a label shows.
#[derive(Clone, Debug, PartialEq)]
pub enum Content {
    Banner(Banner),
    Age(Age),
    Plain { text: String, color: Rgb },
    Panel(Box<Panel>),
}

/// Where a terminal is during this tick.
#[derive(Clone, Copy)]
pub struct Scene<'a> {
    pub display: &'a Display,
    pub frame: Area,
    pub thickness: i32,
    /// Terminal frame that holds the labels, with its position.
    pub parent: Option<(Window, Area)>,
    /// Windows already inside the frame.
    pub siblings: &'a [u32],
    /// Unix time.
    pub now: f64,
}

impl Scene<'_> {
    /// Convert a desktop position to one inside the parent.
    ///
    /// Parameters: self - scene; area - desktop position and size.
    /// Returns: the same area for the parent.
    pub fn inside(&self, area: Area) -> Area {
        let origin = self.parent.map_or(Area::default(), |(_, origin)| origin);
        Area { x: area.x - origin.x, y: area.y - origin.y, ..area }
    }

    /// Name the parent window.
    ///
    /// Parameters: self - scene.
    /// Returns: the window, or nothing for the desktop.
    pub fn parent_window(&self) -> Option<Window> {
        self.parent.map(|(window, _)| window)
    }
}

/// State of the last painting.
#[derive(PartialEq)]
struct Shown {
    owners: Vec<(i32, String)>,
    text: String,
    area: Area,
    inside: Area,
    parent: Option<Window>,
    color: Rgb,
}

/// One label window.
pub struct LabelWindow {
    window: Window,
    canvas: Option<Canvas>,
    pub align: Align,
    y_offset: i32,
    content: Option<Content>,
    /// Full text and title of a panel, written once for each content.
    texts: (String, String),
    collapsed: bool,
    grabbed: bool,
    shown: Option<Shown>,
    painted_at: f64,
    bar: Vec<(i32, i32, Rgb)>,
}

impl LabelWindow {
    /// Prepare a label; its window is created when it is first shown.
    ///
    /// Parameters: align - side; y_offset - distance below the border.
    /// Returns: the label.
    pub fn new(align: Align, y_offset: i32) -> Self {
        Self {
            window: 0, canvas: None, align, y_offset, content: None, texts: Default::default(), collapsed: false,
            grabbed: false, shown: None, painted_at: 0.0, bar: Vec::new(),
        }
    }

    /// Change what the label shows.
    ///
    /// Parameters: self - label; content - new content, or nothing to hide it.
    /// Returns: None.
    pub fn set(&mut self, content: Option<Content>) {
        if self.content == content {
            return;
        }
        if let Some(Content::Panel(panel)) = &content {
            let lists = Panel { skills: Vec::new(), ..(**panel).clone() };
            self.texts = (lists.text(true), lists.text(false));
        }
        self.content = content;
    }

    /// Read the content.
    ///
    /// Parameters: self - label.
    /// Returns: the content, if any.
    pub fn content(&self) -> Option<&Content> {
        self.content.as_ref()
    }

    /// Read the shown position.
    ///
    /// Parameters: self - label.
    /// Returns: the desktop position, or nothing while hidden.
    pub fn area(&self) -> Option<Area> {
        self.shown.as_ref().map(|shown| shown.area)
    }

    /// Tell whether a click belongs to this label.
    ///
    /// Parameters: self - label; window - clicked window.
    /// Returns: true when it does.
    pub fn owns_click(&self, window: Window) -> bool {
        self.grabbed && self.window == window
    }

    /// Fold or unfold a panel.
    ///
    /// Parameters: self - label.
    /// Returns: None.
    pub fn toggle(&mut self) {
        self.collapsed = !self.collapsed;
    }

    /// Tell whether the panel is folded.
    ///
    /// Parameters: self - label.
    /// Returns: true when only its title is shown.
    pub fn collapsed(&self) -> bool {
        self.collapsed
    }

    /// Show the label, repainting it only when something changed.
    ///
    /// Parameters: self - label; scene - terminal; room - largest panel size.
    /// Returns: the label width, 0 when it is hidden.
    pub fn place(&mut self, scene: &Scene, room: Option<(i32, i32)>) -> i32 {
        eprintln!("self=<label> scene=<terminal> room={room:?}");
        let Some(content) = &self.content else { let hidden = self.hide(scene.display); eprintln!("{hidden}"); return hidden };
        let (full, title) = match content {
            Content::Banner(banner) => (banner.text(scene.now), String::new()),
            Content::Age(age) => (age.text(scene.now), String::new()),
            Content::Plain { text, .. } => (text.clone(), String::new()),
            Content::Panel(_) => self.texts.clone(),
        };
        let panel = if let Content::Panel(panel) = content { Some(panel) } else { None };
        let skills = panel.map_or(&[][..], |panel| &panel.skills);
        if full.is_empty() && skills.is_empty() {
            let hidden = self.hide(scene.display); eprintln!("{hidden}"); return hidden;
        }
        let foldable = panel.is_some_and(|panel| !panel.awaits_plan()) && !title.is_empty() && (full != title || !skills.is_empty());
        let clickable = foldable || matches!(content, Content::Age(age) if age.unpushed > 0);
        self.collapsed &= foldable;
        let text = if self.collapsed { title } else { full };
        let measure = |line: &str| scene.display.extent(line);
        let Some(sizes) = text.split('\n').map(measure).collect::<Option<Vec<_>>>() else {
            let hidden = self.hide(scene.display); eprintln!("{hidden}"); return hidden;
        };
        let widest = sizes.iter().map(|size| size.width).max().unwrap_or(0);
        let (line_height, ascent) = (sizes[0].height, sizes[0].ascent);
        let inner = (scene.frame.width - 2 * scene.thickness).max(1);
        let mut lines: Vec<String> = text.split('\n').map(String::from).collect();
        let mut width = inner.min(widest + 2 * PAD_X);
        let mut padding = 2 * PAD_Y;
        if panel.is_some() {
            padding += BAR_SPACE;
            let (widest_room, tallest) = room.unwrap_or((inner, i32::MAX));
            if widest_room < 1 || tallest < padding {
                let hidden = self.hide(scene.display); eprintln!("{hidden}"); return hidden;
            }
            width = inner.min(widest_room).min(PANEL_WIDTH.max(widest + 2 * PAD_X));
            let area = (width - 2 * PAD_X).max(1);
            lines = lines.iter().zip(&sizes).flat_map(|(line, size)| if size.width > area { fit(line, area, measure) } else { vec![line.clone()] }).collect();
            if !skills.is_empty() && !self.collapsed {
                lines.push(String::new());
                lines.extend(fit(&skills.join(", "), area, measure));
            }
            lines.truncate(((tallest - padding) / line_height.max(1)) as usize);
        }
        let area = Area {
            x: label_x(scene.frame, width, scene.thickness, self.align),
            y: scene.frame.y + scene.thickness + self.y_offset,
            width,
            height: padding + line_height * lines.len() as i32,
        };
        let color = match content {
            Content::Banner(banner) => banner.color,
            Content::Age(age) => age.color,
            Content::Plain { color, .. } => *color,
            Content::Panel(_) => TEXT_COLOR,
        };
        let (bar, owners) = panel.map_or_else(Default::default, |p| {
            track(p, (width - 2 * PAD_X).max(1), scene.now, scene.display)
        });
        let wanted = Shown { owners, text: lines.join("\n"), area, inside: scene.inside(area), parent: scene.parent_window(), color };
        let alive = scene.display.exists(self.window, scene.siblings);
        let stale = panel.is_none() && scene.now - self.painted_at >= REDRAW_SECONDS;
        if alive && !stale && bar.len() == self.bar.len() && self.shown.as_ref() == Some(&wanted) {
            if bar != self.bar {
                scene.display.fill(self.window, &pieces(&bar));
                if let Some(canvas) = self.canvas {
                    paint_owners(scene.display, self.window, canvas, &wanted, &bar);
                }
                self.bar = bar;
            }
            self.grab(scene.display, clickable);
            eprintln!("{width}");
            return width;
        }
        if !alive {
            self.create(scene.display);
        }
        self.grab(scene.display, clickable);
        self.paint(scene, &lines, &bar, line_height, ascent, &wanted);
        self.painted_at = scene.now;
        self.bar = bar;
        self.shown = Some(wanted);
        eprintln!("{width}");
        width
    }

    /// Create the window again.
    ///
    /// Parameters: self - label; display - display.
    /// Returns: None.
    fn create(&mut self, display: &Display) {
        if let Some(canvas) = self.canvas.take() {
            display.end(canvas);
        }
        self.window = display.create(c"phrase-outline-strip", BACKGROUND, Some(OPACITY));
        self.canvas = display.canvas(self.window);
        self.grabbed = false;
        self.shown = None;
    }

    /// Paint the label at its place.
    ///
    /// Parameters: self - label; scene - terminal; lines - text; bar - workflow bar;
    /// line_height, ascent - font size; wanted - position and color.
    /// Returns: None.
    fn paint(&self, scene: &Scene, lines: &[String], bar: &[(i32, i32, Rgb)], line_height: i32, ascent: i32, wanted: &Shown) {
        eprintln!("self=<label> scene=<terminal> lines=<private> bar={bar:?} line_height={line_height} ascent={ascent} wanted=<label>");
        let display = scene.display;
        let Area { width, height, .. } = wanted.area;
        if matches!(self.content, Some(Content::Panel(_))) {
            // The finished picture appears at once, so a large panel does not flicker.
            let picture = display.picture(width, height);
            display.fill(picture, &pieces(bar));
            if let Some(canvas) = display.canvas(picture) {
                paint_owners(display, picture, canvas, wanted, bar);
                for (at, line) in (0..).zip(lines) {
                    display.text(canvas, PAD_X, PAD_Y + ascent + at * line_height + BAR_SPACE, line, TEXT_COLOR);
                }
                display.end(canvas);
            }
            if self.collapsed && width >= 7 {
                let arrow = [(-3, -3, 2), (2, -3, 2), (-2, -2, 2), (1, -2, 2), (-1, -1, 3)];
                let line = |(x, y, width): (i32, i32, i32)| (Area { x: wanted.area.width / 2 + x, y: height + y, width, height: 1 }, TEXT_COLOR);
                display.fill(picture, &arrow.map(line));
            }
            display.place(self.window, wanted.inside, wanted.parent, BACKGROUND, OPACITY, Some(picture));
            eprintln!("None");
            return;
        }
        let banner = if let Some(Content::Banner(banner)) = &self.content { Some(banner) } else { None };
        let background = banner.map_or(BACKGROUND, Banner::background);
        display.place(self.window, wanted.inside, wanted.parent, background, OPACITY, None);
        for (at, line) in (0..).zip(lines) {
            let mut x = PAD_X;
            for (run, color) in self.runs(line, wanted.color) {
                if let Some(canvas) = self.canvas {
                    display.text(canvas, x, PAD_Y + ascent + at * line_height, &run, color);
                }
                x += display.extent(&run).map_or(0, |size| size.width);
            }
        }
        if banner.is_some_and(Banner::cycles) {
            display.outline(self.window, width, height, CYCLE_COLOR, 2);
        }
        if banner.is_some_and(|banner| banner.preferred) {
            display.fill(self.window, &[(Area { x: 0, y: height - 2, width, height: 2 }, PREFERRED_COLOR)]);
        }
        eprintln!("None");
    }

    /// Split a line into colored runs; commit counts have their own colors.
    ///
    /// Parameters: self - label; line - text; color - main color.
    /// Returns: the runs in order.
    fn runs(&self, line: &str, color: Rgb) -> Vec<(String, Rgb)> {
        let counts = line.split_once(" · ").filter(|(counts, _)| counts.starts_with(['↑', '↓']));
        let Some((counts, rest)) = counts.filter(|_| matches!(self.content, Some(Content::Age(_)))) else {
            return vec![(line.to_string(), color)];
        };
        let shade = |count: &str| if count.starts_with('↑') { UNPUSHED_COLOR } else { BEHIND_COLOR };
        let mut result: Vec<_> = counts.split(' ').map(|count| (format!("{count} "), shade(count))).collect();
        result.push((format!("· {rest}"), color));
        result
    }

    /// Receive clicks only while they do something.
    ///
    /// Parameters: self - label; display - display; wanted - receive clicks.
    /// Returns: None.
    fn grab(&mut self, display: &Display, wanted: bool) {
        if self.grabbed != wanted && self.window != 0 {
            display.grab_clicks(self.window, wanted);
            self.grabbed = wanted;
        }
    }

    /// Hide the label.
    ///
    /// Parameters: self - label; display - display.
    /// Returns: 0, the width of a hidden label.
    pub fn hide(&mut self, display: &Display) -> i32 {
        if self.shown.take().is_some() {
            display.hide(self.window);
        }
        0
    }

    /// Remove the label's window.
    ///
    /// Parameters: self - label; display - display.
    /// Returns: None.
    pub fn destroy(&mut self, display: &Display) {
        if let Some(canvas) = self.canvas.take() {
            display.end(canvas);
        }
        if self.window != 0 {
            display.destroy(self.window);
        }
        self.window = 0;
        self.shown = None;
        self.grabbed = false;
    }
}

/// Place the pieces of the workflow bar in the panel.
///
/// Parameters: bar - left edge, width and color.
/// Returns: areas and colors.
fn pieces(bar: &[(i32, i32, Rgb)]) -> Vec<(Area, Rgb)> {
    bar.iter().map(|(left, width, color)| (Area { x: PAD_X + left, y: PAD_Y, width: *width, height: BAR_HEIGHT }, *color)).collect()
}

/// Break a line to a pixel width, at spaces when possible.
///
/// Parameters: line - text; width - pixels; measure - text size.
/// Returns: the lines.
fn fit(line: &str, width: i32, measure: impl Fn(&str) -> Option<super::display::Extent>) -> Vec<String> {
    let mut result = Vec::new();
    let mut rest = line;
    while !rest.is_empty() {
        let ends: Vec<usize> = rest.char_indices().skip(1).map(|(at, _)| at).chain([rest.len()]).collect();
        let fitting = ends.partition_point(|end| measure(&rest[..*end]).is_some_and(|size| size.width <= width));
        let mut end = ends[fitting.saturating_sub(1)];
        if end < rest.len() {
            let next = rest[end..].chars().next().map_or(0, char::len_utf8);
            end = rest[..end + next].rfind(' ').filter(|space| *space > 0).unwrap_or(end);
        }
        result.push(rest[..end].trim_end().to_string());
        rest = rest[end..].trim_start();
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::outline::display::Extent;

    /// Lines break at spaces, and a long word is cut.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn breaks_lines_to_the_width() {
        let measure = |text: &str| Some(Extent { width: text.chars().count() as i32, height: 1, ascent: 1 });
        assert_eq!(fit("ab cde f", 5, measure), ["ab", "cde f"]);
        assert_eq!(fit("ab cd", 5, measure), ["ab cd"]);
        assert_eq!(fit("äöüß x", 2, measure), ["äö", "üß", "x"]);
        assert_eq!(fit("abc", 0, measure), ["a", "b", "c"]);
    }
}

/// Repaint labels with the active color on both full and pulse-only frames.
/// Parameters: display - X connection; target - drawable; canvas - text surface;
/// wanted - panel dimensions and owners; bar - colored step spans.
/// Returns: None.
fn paint_owners(display: &Display, target: Window, canvas: Canvas, wanted: &Shown, bar: &[(i32, i32, Rgb)]) {
    eprintln!("display=<X> target={target} canvas=<surface> wanted=<panel> bar={bar:?}");
    let mut next = PAD_X;
    for (center, label) in &wanted.owners {
        let Some(size) = display.extent(label) else { continue };
        let Some((_, _, color)) = bar.iter().find(|(x, w, _)| x <= center && *center < x + w) else { continue };
        let width = size.width + 4;
        let x = (PAD_X + center - width / 2).min(wanted.area.width - PAD_X - width).max(next);
        let y = PAD_Y + (BAR_HEIGHT - size.height) / 2 + size.ascent;
        display.fill(target, &[(Area { x, y: PAD_Y, width, height: BAR_HEIGHT }, *color)]);
        display.text(canvas, x + 2, y, label, [9, 28, 38]);
        next = x + width + 1;
    }
    eprintln!("None");
}

/// Make room for active text by scaling the other spans together.
/// Parameters: panel - workflow; width - strip pixels; now - frame time; display - font metrics.
/// Returns: step colors and label centers after reserving text widths.
fn track(panel: &Panel, width: i32, now: f64, display: &Display) -> (Vec<(i32, i32, Rgb)>, Vec<(i32, String)>) {
    eprintln!("panel=<workflow> width={width} now={now} display=<X>");
    let mut bar = panel.bar(width, now);
    let mut owners = panel.owners(width);
    let sizes: Vec<_> = owners.iter().map(|(_, label)| display.extent(label).map_or(0, |s| s.width + 4)).collect();
    let remaining = (width - sizes.iter().sum::<i32>()).max(0);
    let mut offset = 0;
    let mut active = owners.iter_mut().zip(sizes).peekable();
    for (x, length, _) in &mut bar {
        let start = *x * remaining / width + offset;
        let mut end = (*x + *length) * remaining / width + offset;
        if active.peek().is_some_and(|((center, _), _)| *center == *x + *length / 2) {
            let ((center, _), size) = active.next().unwrap();
            offset += size;
            end += size;
            *center = (start + end) / 2;
        }
        *x = start;
        *length = end - start;
    }
    eprintln!("bar={bar:?} owners={owners:?}");
    (bar, owners)
}
