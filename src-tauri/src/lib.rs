use std::path::PathBuf;
use std::sync::Mutex;
use std::time::Duration;

use tauri::window::Color;
use tauri::{Manager, PhysicalPosition, PhysicalSize, RunEvent, State, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

/// Holds the running Python inference sidecar so we can shut it down on exit.
#[derive(Default)]
struct SidecarState(Mutex<Option<CommandChild>>);

/// Shared by the window and the sidecar, so no website or other program can use the agent.
struct Token(String);

fn new_token() -> String {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).expect("Windows could not provide random numbers");
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

#[tauri::command]
fn sidecar_token(token: State<'_, Token>) -> String {
    token.0.clone()
}

const PAPER: Color = Color(0xed, 0xea, 0xe1, 0xff);
const PAPER_DARK: Color = Color(0x15, 0x14, 0x12, 0xff);

/// This file exists while Juno is dark, so its window can open in the right colour.
fn dark_marker(app: &tauri::AppHandle) -> Option<PathBuf> {
    app.path().app_config_dir().ok().map(|dir| dir.join("dark"))
}

fn paint_window(app: &tauri::AppHandle, dark: bool) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.set_background_color(Some(if dark { PAPER_DARK } else { PAPER }));
    }
}

#[tauri::command]
fn remember_theme(app: tauri::AppHandle, dark: bool) {
    paint_window(&app, dark);
    let Some(marker) = dark_marker(&app) else { return };
    if dark {
        if let Some(dir) = marker.parent() {
            let _ = std::fs::create_dir_all(dir);
        }
        let _ = std::fs::write(marker, "");
    } else {
        let _ = std::fs::remove_file(marker);
    }
}

const ORB: f64 = 132.0;
const ORB_WIDE: f64 = 400.0;

/// Where the user left the small Juno: its right edge and its top.
fn orb_file(app: &tauri::AppHandle) -> Option<PathBuf> {
    app.path().app_config_dir().ok().map(|dir| dir.join("orb"))
}

/// Puts the small Juno's right edge and top there, but always whole on a screen.
fn place_orb(window: &WebviewWindow, right: i32, top: i32, wide: bool) {
    let monitors = window.available_monitors().unwrap_or_default();
    let on = monitors.iter().find(|m| {
        let (at, size) = (m.position(), m.size());
        right > at.x && right <= at.x + size.width as i32 && top >= at.y && top < at.y + size.height as i32
    });
    let Some(monitor) = on.cloned().or_else(|| window.primary_monitor().ok().flatten()) else { return };
    let scale = monitor.scale_factor();
    let width = ((if wide { ORB_WIDE } else { ORB }) * scale) as i32;
    let height = (ORB * scale) as i32;
    let area = monitor.work_area();
    let (x0, y0) = (area.position.x, area.position.y);
    let (x1, y1) = (x0 + area.size.width as i32, y0 + area.size.height as i32);
    let (right, top) = if on.is_some() { (right, top) } else { (x1 - 24, y1 - height - 24) };
    let x = (right - width).min(x1 - width).max(x0);
    let y = top.min(y1 - height).max(y0);
    let _ = window.set_size(PhysicalSize::new(width as u32, height as u32));
    let _ = window.set_position(PhysicalPosition::new(x, y));
}

fn orb_corner(window: &WebviewWindow) -> Option<(i32, i32)> {
    let (at, size) = (window.outer_position().ok()?, window.outer_size().ok()?);
    Some((at.x + size.width as i32, at.y))
}

fn close_orb(app: &tauri::AppHandle) {
    let Some(window) = app.get_webview_window("orb") else { return };
    if let (Some((right, top)), Some(file)) = (orb_corner(&window), orb_file(app)) {
        let _ = std::fs::write(file, format!("{right} {top}"));
    }
    let _ = window.destroy();
}

/// A small Juno on top of other windows. It never takes the keyboard away from them.
#[tauri::command]
async fn show_orb(app: tauri::AppHandle, show: bool) -> Result<(), String> {
    if !show {
        close_orb(&app);
        return Ok(());
    }
    if app.get_webview_window("orb").is_some() {
        return Ok(());
    }
    let window = WebviewWindowBuilder::new(&app, "orb", WebviewUrl::default())
        .title("Juno")
        .inner_size(ORB, ORB)
        .decorations(false)
        .transparent(true)
        .background_color(Color(0, 0, 0, 0))
        .shadow(false)
        .resizable(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .focused(false)
        .focusable(false)
        .visible(false)
        .build()
        .map_err(|e| e.to_string())?;
    let saved = orb_file(&app).and_then(|file| std::fs::read_to_string(file).ok()).unwrap_or_default();
    let mut numbers = saved.split_whitespace().filter_map(|n| n.parse().ok());
    let (right, top) = (numbers.next().unwrap_or(i32::MIN), numbers.next().unwrap_or(i32::MIN));
    place_orb(&window, right, top, false);
    window.show().map_err(|e| e.to_string())
}

#[tauri::command]
async fn orb_size(app: tauri::AppHandle, wide: bool) {
    if let Some(window) = app.get_webview_window("orb") {
        if let Some((right, top)) = orb_corner(&window) {
            place_orb(&window, right, top, wide);
        }
    }
}

#[tauri::command]
async fn show_main(app: tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

/// Spawn the bundled Python inference sidecar (`juno-sidecar`).
///
/// The sidecar is a self-contained executable produced by PyInstaller and
/// registered in `tauri.conf.json` under `bundle.externalBin`. Tauri resolves
/// the correct per-platform binary (it appends the target triple), so this code
/// is identical on Windows and macOS.
fn spawn_sidecar(app: &tauri::AppHandle) -> Result<CommandChild, String> {
    let sidecar = app
        .shell()
        .sidecar("juno-sidecar")
        .map_err(|e| format!("failed to create sidecar command: {e}"))?
        // Bind only to localhost; the UI talks to it over HTTP on 8765.
        .env("HOST", "127.0.0.1")
        .env("PORT", "8765")
        .env("JUNO_TOKEN", &app.state::<Token>().0);

    let (mut rx, child) = sidecar
        .spawn()
        .map_err(|e| format!("failed to spawn sidecar: {e}"))?;

    // Drain the sidecar's stdout/stderr so it never blocks on a full pipe and
    // so its logs are visible in the dev console.
    tauri::async_runtime::spawn(async move {
        while let Some(event) = rx.recv().await {
            match event {
                CommandEvent::Stdout(line) => {
                    println!("[sidecar] {}", String::from_utf8_lossy(&line));
                }
                CommandEvent::Stderr(line) => {
                    eprintln!("[sidecar] {}", String::from_utf8_lossy(&line));
                }
                CommandEvent::Terminated(payload) => {
                    eprintln!("[sidecar] terminated: {:?}", payload);
                    break;
                }
                _ => {}
            }
        }
    });

    Ok(child)
}

/// Dropping the child closes its stdin, which tells the sidecar to free the GPU, remove
/// its temporary files and exit. Killing it would skip all that.
fn free_sidecar(app: &tauri::AppHandle) {
    let child = app.state::<SidecarState>().0.lock().unwrap().take();
    drop(child);
}

/// Restart the sidecar on demand (exposed to the frontend if ever needed).
#[tauri::command]
fn restart_sidecar(app: tauri::AppHandle, state: State<'_, SidecarState>) -> Result<(), String> {
    if let Some(child) = state.0.lock().unwrap().take() {
        let _ = child.kill();
    }
    let child = spawn_sidecar(&app)?;
    *state.0.lock().unwrap() = Some(child);
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_store::Builder::default().build())
        .manage(SidecarState::default())
        .manage(Token(new_token()))
        .invoke_handler(tauri::generate_handler![restart_sidecar, sidecar_token, remember_theme, show_orb, orb_size, show_main])
        .on_window_event(|window, event| {
            // Juno ends with its main window, so the small one must not keep it open.
            if window.label() == "main" && matches!(event, WindowEvent::CloseRequested { .. }) {
                close_orb(window.app_handle());
                free_sidecar(window.app_handle());
                // Closed while minimised, the window can take minutes to go.
                std::thread::spawn(|| {
                    std::thread::sleep(Duration::from_secs(5));
                    std::process::exit(0);
                });
            }
        })
        .setup(|app| {
            if dark_marker(app.handle()).is_some_and(|marker| marker.exists()) {
                paint_window(app.handle(), true);
            }
            match spawn_sidecar(&app.handle()) {
                Ok(child) => {
                    let state = app.state::<SidecarState>();
                    *state.0.lock().unwrap() = Some(child);
                }
                Err(err) => {
                    // Non-fatal: the user can still point at an external sidecar.
                    eprintln!("Could not start bundled sidecar: {err}");
                }
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Juno")
        .run(|app_handle, event| {
            if let RunEvent::Exit = event {
                free_sidecar(app_handle);
            }
        });
}
