//! Turns a provider icon into a tinted, centered and cached PNG.

use super::pixbuf::{self, Picture};
use sha2::{Digest, Sha256};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU32, Ordering};

const KINDS: [&str; 12] = [
    "antigravity", "api", "claude", "cline", "codex", "generic", "grok", "nvidia", "opencode", "openrouter", "qwen",
    "vibe",
];
/// Width and height of a logo; Kitty scales it to the window.
const SIDE: usize = 1024;

/// Name the icon of a harness.
///
/// Parameters: name - harness in any case.
/// Returns: a bundled icon name.
pub fn kind(name: &str) -> &'static str {
    let name = name.trim().to_lowercase();
    KINDS.into_iter().find(|known| *known == name).unwrap_or("generic")
}

/// Find the best icon file, vector first.
///
/// Parameters: name - icon name; folders - icon folders in order.
/// Returns: the name used and its file, or nothing when no icon is installed.
fn icon(name: &'static str, folders: &[PathBuf]) -> Option<(&'static str, PathBuf)> {
    let endings: &[&str] = if pixbuf::reads_svg() { &["svg", "png"] } else { &["png"] };
    let find = |name: &'static str, endings: &[&str]| {
        let files = folders.iter().flat_map(|folder| endings.iter().map(move |end| folder.join(format!("{name}.{end}"))));
        files.into_iter().find(|file| file.is_file()).map(|file| (name, file))
    };
    find(name, endings).or_else(|| find("generic", &["png"]))
}

/// Make the logo picture of a harness, or reuse the cached one.
///
/// Parameters: name - harness; color - six hexadecimal digits; opacity - strength;
/// folders - icon folders; cache - folder for finished pictures.
/// Returns: the PNG file, or why it could not be made.
pub fn tinted(name: &str, color: &str, opacity: f64, folders: &[PathBuf], cache: &Path) -> Result<PathBuf, String> {
    static NEXT: AtomicU32 = AtomicU32::new(0);
    let color = color.trim_start_matches('#').to_lowercase();
    let code = u32::from_str_radix(&color, 16).ok().filter(|_| color.len() == 6);
    let [_, red, green, blue] = code.ok_or_else(|| format!("invalid color {color}"))?.to_be_bytes();
    let (name, source) = icon(kind(name), folders).ok_or("no logo icon is installed")?;
    let content = fs::read(&source).map_err(|error| error.to_string())?;
    let options = format!("|center-v2|{color}|{opacity:.4}|{SIDE}x{SIDE}|1.0000");
    let digest: String =
        Sha256::new().chain_update(&content).chain_update(options).finalize()[..6].iter().map(|b| format!("{b:02x}")).collect();
    let strength = (opacity * 1000.0).round_ties_even();
    let path = cache.join(format!("{name}-{color}-{strength}-{SIDE}x{SIDE}-{digest}.png"));
    if fs::metadata(&path).is_ok_and(|file| file.len() > 8) {
        return Ok(path);
    }
    fs::create_dir_all(cache).map_err(|error| error.to_string())?;
    let mut picture = pixbuf::load(&source, SIDE)?;
    if source.extension().is_some_and(|end| end == "svg") {
        shade(&mut picture);
    }
    let canvas = center(&picture, [red, green, blue], opacity);
    // Kitty may read the picture at any time, so it appears only when complete.
    let number = NEXT.fetch_add(1, Ordering::Relaxed);
    let draft = cache.join(format!(".kitty-bg-{}-{number}.png", std::process::id()));
    let saved = pixbuf::save(&canvas, &draft).and_then(|()| fs::rename(&draft, &path).map_err(|error| error.to_string()));
    if saved.is_err() {
        // The draft may not exist when saving failed.
        let _ = fs::remove_file(&draft);
    }
    saved.map(|()| path)
}

/// Keep the inner detail of a colored icon as lighter and stronger tones.
///
/// Parameters: picture - icon, whose alpha values change in place.
/// Returns: None.
fn shade(picture: &mut Picture) {
    let solid = || picture.pixels.chunks_exact(4).filter(|pixel| pixel[3] == 255).map(|pixel| pixel[1]);
    let (Some(low), Some(peak)) = (solid().min(), solid().max()) else { return };
    if low == peak {
        return;
    }
    for pixel in picture.pixels.chunks_exact_mut(4) {
        let part = f64::from(pixel[1].min(peak)) / f64::from(peak);
        let tone = (255.0 * (0.65 + 0.35 * part)).round_ties_even();
        pixel[3] = (f64::from(pixel[3]) * tone / 255.0).round_ties_even() as u8;
    }
}

/// Tint an icon and center its visible part on a square canvas.
///
/// Parameters: picture - icon no larger than the canvas; color - tint; opacity - strength.
/// Returns: the canvas; empty when the icon is invisible.
fn center(picture: &Picture, color: [u8; 3], opacity: f64) -> Picture {
    let alpha: Vec<u8> = picture
        .pixels
        .chunks_exact(4)
        .map(|pixel| (f64::from(pixel[3]) * opacity).round_ties_even() as u8)
        .collect();
    let mut canvas = Picture { width: SIDE, height: SIDE, pixels: vec![0; SIDE * SIDE * 4] };
    let visible = || alpha.iter().enumerate().filter(|(_, alpha)| **alpha > 0).map(|(at, _)| at);
    let columns = || visible().map(|at| at % picture.width);
    let (Some(first), Some(last), Some(left), Some(right)) =
        (visible().next(), visible().next_back(), columns().min(), columns().max())
    else {
        return canvas;
    };
    let (top, bottom) = (first / picture.width, last / picture.width);
    let (x, y) = ((SIDE - (right + 1 - left)) / 2, (SIDE - (bottom + 1 - top)) / 2);
    for row in top..=bottom {
        for column in left..=right {
            let target = ((y + row - top) * SIDE + x + column - left) * 4;
            canvas.pixels[target..target + 3].copy_from_slice(&color);
            canvas.pixels[target + 3] = alpha[row * picture.width + column];
        }
    }
    canvas
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The visible part is centered and tinted at the chosen strength.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn centers_the_visible_part() {
        let mut pixels = vec![0; 8 * 4 * 4];
        pixels[(8 + 1) * 4 + 3] = 255;
        pixels[(8 + 2) * 4 + 3] = 255;
        let canvas = center(&Picture { width: 8, height: 4, pixels }, [1, 2, 3], 0.5);
        let shown: Vec<_> = canvas.pixels.chunks_exact(4).enumerate().filter(|(_, pixel)| pixel[3] > 0).collect();
        let at = SIDE * (SIDE - 1) / 2 / SIDE * SIDE + SIDE / 2 - 1;
        assert_eq!(shown, [(at, &[1, 2, 3, 128][..]), (at + 1, &[1, 2, 3, 128][..])]);
    }

    /// One color stays unchanged; darker details become weaker.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn keeps_inner_detail() {
        let shaded = |pixels: &[u8]| {
            let mut picture = Picture { width: pixels.len() / 4, height: 1, pixels: pixels.to_vec() };
            shade(&mut picture);
            picture.pixels.chunks_exact(4).map(|pixel| pixel[3]).collect::<Vec<_>>()
        };
        assert_eq!(shaded(&[0, 9, 0, 255, 0, 9, 0, 100]), [255, 100]);
        assert_eq!(shaded(&[0, 0, 0, 255, 0, 200, 0, 255]), [166, 255]);
    }

    /// Names ignore case, and unknown harnesses get the common icon.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn names_icons() {
        assert_eq!([" Codex ", "VIBE", "", "local"].map(kind), ["codex", "vibe", "generic", "generic"]);
    }
}
