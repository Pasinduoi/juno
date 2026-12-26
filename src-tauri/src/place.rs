//! Remembers where the window was and how big.

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};

use tauri::{Manager, PhysicalPosition, PhysicalSize, WebviewWindow};

/// Maximising shows a window, and Juno may start hidden. So this waits until it opens.
static MAXIMISE: AtomicBool = AtomicBool::new(false);

fn file(app: &tauri::AppHandle) -> Option<PathBuf> {
    app.path().app_config_dir().ok().map(|dir| dir.join("window"))
}

/// Left, top, width, height, and whether it was maximised.
fn saved(app: &tauri::AppHandle) -> Option<(i32, i32, u32, u32, bool)> {
    parse(&std::fs::read_to_string(file(app)?).ok()?)
}

fn parse(text: &str) -> Option<(i32, i32, u32, u32, bool)> {
    let n: Vec<i64> = text.split_whitespace().map(|n| n.parse().ok()).collect::<Option<_>>()?;
    let [x, y, w, h, max] = n[..] else { return None };
    Some((x.try_into().ok()?, y.try_into().ok()?, w.try_into().ok()?, h.try_into().ok()?, max == 1))
}

/// Where a maximised window goes back to. It must be on the same screen, because that is
/// the one it is maximised on next time.
fn under_maximised(window: &WebviewWindow, before: Option<(i32, i32, u32, u32, bool)>) -> (i32, i32, u32, u32) {
    let (x, y, w, h, _) = before.unwrap_or((0, 0, 1180, 800, true));
    let Some(screen) = window.current_monitor().ok().flatten() else { return (x, y, w, h) };
    let (at, size) = (screen.position(), screen.size());
    let (x, y) = on_screen((x, y), (at.x, at.y), (size.width as i32, size.height as i32));
    (x, y, w, h)
}

fn on_screen((x, y): (i32, i32), at: (i32, i32), size: (i32, i32)) -> (i32, i32) {
    let there = x >= at.0 - 20 && x < at.0 + size.0 - 200 && y >= at.1 - 20 && y < at.1 + size.1 - 40;
    if there { (x, y) } else { (at.0 + 40, at.1 + 40) }
}

pub fn save(app: &tauri::AppHandle) {
    let Some(window) = app.get_webview_window("main") else { return };
    if window.is_minimized().unwrap_or(true) || !window.is_visible().unwrap_or(false) {
        return;
    }
    let max = window.is_maximized().unwrap_or(false);
    let now = window.outer_position().ok().zip(window.inner_size().ok());
    // A maximised window keeps the size it goes back to.
    let place = if max { Some(under_maximised(&window, saved(app))) } else { now.map(|(at, size)| (at.x, at.y, size.width, size.height)) };
    let (x, y, w, h) = place.unwrap_or_default();
    if let Some(file) = file(app) {
        if let Some(dir) = file.parent() {
            let _ = std::fs::create_dir_all(dir);
        }
        let _ = std::fs::write(file, format!("{x} {y} {w} {h} {}", max as u8));
    }
}

/// Whether enough of its top bar is on a screen to take hold of it.
fn reachable(window: &WebviewWindow, x: i32, y: i32, w: u32) -> bool {
    window.available_monitors().unwrap_or_default().iter().any(|m| {
        let (at, size) = (m.position(), m.size());
        let across = (x + w as i32).min(at.x + size.width as i32) - x.max(at.x);
        across >= 200 && y >= at.y - 20 && y + 40 < at.y + size.height as i32
    })
}

/// Before the window is shown.
pub fn restore(app: &tauri::AppHandle) {
    let (Some(window), Some((x, y, w, h, max))) = (app.get_webview_window("main"), saved(app)) else { return };
    if w >= 300 && h >= 300 && reachable(&window, x, y, w) {
        let _ = window.set_position(PhysicalPosition::new(x, y));
        let _ = window.set_size(PhysicalSize::new(w, h));
    }
    MAXIMISE.store(max, Ordering::SeqCst);
}

/// Just before the window opens.
pub fn opening(window: &WebviewWindow) {
    if MAXIMISE.swap(false, Ordering::SeqCst) {
        let _ = window.maximize();
    }
}

#[cfg(test)]
mod tests {
    use super::{on_screen, parse};

    #[test]
    fn stays_on_the_screen_it_is_maximised_on() {
        assert_eq!(on_screen((26, 26), (1920, 0), (1920, 1080)), (1960, 40));
        assert_eq!(on_screen((26, 26), (0, 0), (1920, 1080)), (26, 26));
        assert_eq!(on_screen((26, 26), (-1920, 100), (1920, 1080)), (-1880, 140));
    }

    #[test]
    fn reads_only_what_it_wrote() {
        assert_eq!(parse("-1900 40 1180 800 1"), Some((-1900, 40, 1180, 800, true)));
        for bad in ["", "1 2 3 4", "1 2 -3 4 0", "a b c d e", "1 2 3 4 5 6", "99999999999 2 3 4 0"] {
            assert_eq!(parse(bad), None);
        }
    }
}
