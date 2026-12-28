mod dropped;
mod place;

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::window::Color;
use tauri::{Manager, PhysicalPosition, PhysicalSize, RunEvent, State, WebviewEvent, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

/// Holds the running Python inference sidecar so we can shut it down on exit.
#[derive(Default)]
struct SidecarState(Mutex<Option<CommandChild>>);

/// Set once Juno really ends. Until then closing the window only hides it.
static QUITTING: AtomicBool = AtomicBool::new(false);

/// How Juno is started with Windows: in the tray, without its window.
const HIDDEN: &str = "--hidden";
/// `Juno.exe --quit` ends a Juno that runs in the tray, for updates.
const QUIT: &str = "--quit";

/// Must be the same for every window, or the second one can't open. The first three are
/// the defaults. The last keeps reminders and questions on time after hours in the tray.
const WEBVIEW: &str = "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection,IntensiveWakeUpThrottling";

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

fn keep_orb_place(app: &tauri::AppHandle, window: &WebviewWindow) {
    if let (Some((right, top)), Some(file)) = (orb_corner(window), orb_file(app)) {
        let _ = std::fs::write(file, format!("{right} {top}"));
    }
}

fn close_orb(app: &tauri::AppHandle) {
    let Some(window) = app.get_webview_window("orb") else { return };
    keep_orb_place(app, &window);
    let _ = window.destroy();
}

/// A small Juno on top of other windows. It never takes the keyboard away from them.
/// `ready` keeps it loaded but hidden, so that it is there at once when its name is called.
#[tauri::command]
async fn show_orb(app: tauri::AppHandle, show: bool, ready: bool) -> Result<(), String> {
    if !show && !ready {
        close_orb(&app);
        return Ok(());
    }
    if let Some(window) = app.get_webview_window("orb") {
        if show {
            return window.show().map_err(|e| e.to_string());
        }
        keep_orb_place(&app, &window);
        return window.hide().map_err(|e| e.to_string());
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
        .additional_browser_args(WEBVIEW)
        .build()
        .map_err(|e| e.to_string())?;
    let saved = orb_file(&app).and_then(|file| std::fs::read_to_string(file).ok()).unwrap_or_default();
    let mut numbers = saved.split_whitespace().filter_map(|n| n.parse().ok());
    let (right, top) = (numbers.next().unwrap_or(i32::MIN), numbers.next().unwrap_or(i32::MIN));
    place_orb(&window, right, top, false);
    if show { window.show().map_err(|e| e.to_string()) } else { Ok(()) }
}

#[tauri::command]
async fn orb_size(app: tauri::AppHandle, wide: bool) {
    if let Some(window) = app.get_webview_window("orb") {
        if let Some((right, top)) = orb_corner(&window) {
            place_orb(&window, right, top, wide);
        }
    }
}

fn open_window(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        place::opening(&window);
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

#[tauri::command]
async fn show_main(app: tauri::AppHandle) {
    open_window(&app);
}

/// Ends Juno the same way as its window did, so that chats are saved and the card is freed.
fn quit(app: &tauri::AppHandle) {
    QUITTING.store(true, Ordering::SeqCst);
    match app.get_webview_window("main") {
        Some(window) => {
            let _ = window.close();
        }
        None => app.exit(0),
    }
}

/// This file exists when closing the window should end Juno.
fn ends_marker(app: &tauri::AppHandle) -> Option<PathBuf> {
    app.path().app_config_dir().ok().map(|dir| dir.join("close-ends"))
}

fn stays_open(app: &tauri::AppHandle) -> bool {
    !ends_marker(app).is_some_and(|marker| marker.exists())
}

#[cfg(windows)]
mod start_with_windows {
    use winreg::{enums::HKEY_CURRENT_USER, RegKey};

    const RUN: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";
    /// Where Task Manager notes what the user switched off there.
    const SWITCHED_OFF: &str = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run";
    const NAME: &str = "Juno";

    pub fn is_on() -> bool {
        let user = RegKey::predef(HKEY_CURRENT_USER);
        let listed = user.open_subkey(RUN).and_then(|key| key.get_value::<String, _>(NAME)).is_ok();
        let off = user.open_subkey(SWITCHED_OFF).and_then(|key| key.get_raw_value(NAME))
            .is_ok_and(|value| value.bytes.first().is_some_and(|b| b & 1 == 1));
        listed && !off
    }

    pub fn set(on: bool) -> std::io::Result<()> {
        let user = RegKey::predef(HKEY_CURRENT_USER);
        if let Ok(key) = user.open_subkey_with_flags(SWITCHED_OFF, winreg::enums::KEY_SET_VALUE) {
            let _ = key.delete_value(NAME);
        }
        let (key, _) = user.create_subkey(RUN)?;
        if on {
            let exe = std::env::current_exe()?;
            return key.set_value(NAME, &format!("\"{}\" {}", exe.display(), super::HIDDEN));
        }
        match key.delete_value(NAME) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => Err(e),
            _ => Ok(()),
        }
    }
}

#[cfg(not(windows))]
mod start_with_windows {
    pub fn is_on() -> bool {
        false
    }
    pub fn set(_on: bool) -> std::io::Result<()> {
        Err(std::io::Error::other("Only on Windows"))
    }
}

#[derive(serde::Serialize)]
struct Background {
    stays: bool,
    starts: bool,
}

/// Whether Juno goes on without its window, and whether it starts with Windows.
#[tauri::command]
fn background(app: tauri::AppHandle) -> Background {
    Background { stays: stays_open(&app), starts: start_with_windows::is_on() }
}

#[tauri::command]
fn set_background(app: tauri::AppHandle, stays: Option<bool>, starts: Option<bool>) -> Result<Background, String> {
    if let (Some(stays), Some(marker)) = (stays, ends_marker(&app)) {
        if stays {
            let _ = std::fs::remove_file(&marker);
        } else {
            if let Some(dir) = marker.parent() {
                let _ = std::fs::create_dir_all(dir);
            }
            std::fs::write(&marker, "").map_err(|e| e.to_string())?;
        }
    }
    if let Some(starts) = starts {
        start_with_windows::set(starts).map_err(|e| e.to_string())?;
    }
    Ok(background(app))
}

/// The icon next to the clock. A click opens Juno, a right click also offers to end it.
fn add_tray(app: &tauri::AppHandle) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "Open Juno", true, None::<&str>)?;
    let end = MenuItem::with_id(app, "quit", "Quit Juno", true, None::<&str>)?;
    let mut tray = TrayIconBuilder::with_id("juno")
        .tooltip("Juno")
        .menu(&Menu::with_items(app, &[&open, &end])?)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open" => open_window(app),
            "quit" => quit(app),
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                open_window(tray.app_handle());
            }
        });
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(icon.clone());
    }
    tray.build(app)?;
    Ok(())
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
        // Must be first. A second Juno hands over to the one that already runs, and ends.
        .plugin(tauri_plugin_single_instance::init(|app, args, _| {
            if args.iter().any(|a| a == QUIT) {
                quit(app);
            } else if !args.iter().any(|a| a == HIDDEN) {
                open_window(app);
            }
        }))
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_store::Builder::default().build())
        .manage(SidecarState::default())
        .manage(Token(new_token()))
        .manage(dropped::Dropped::default())
        .invoke_handler(tauri::generate_handler![restart_sidecar, sidecar_token, remember_theme, show_orb, orb_size, show_main, background, set_background, dropped::dropped, dropped::read_dropped])
        .on_window_event(|window, event| {
            if window.label() != "main" {
                return;
            }
            match event {
                WindowEvent::DragDrop(event) => dropped::note(window.app_handle(), event),
                // Also when it loses the focus, because Windows can end Juno without closing it.
                WindowEvent::Focused(false) => place::save(window.app_handle()),
                _ => {}
            }
            if let WindowEvent::CloseRequested { api, .. } = event {
                place::save(window.app_handle());
                // Without a tray icon there would be no way back to a hidden window.
                let app = window.app_handle();
                if !QUITTING.load(Ordering::SeqCst) && stays_open(app) && app.tray_by_id("juno").is_some() {
                    api.prevent_close();
                    let _ = window.hide();
                    return;
                }
                // Juno ends with its main window, so the small one must not keep it open.
                close_orb(window.app_handle());
                free_sidecar(window.app_handle());
                // Closed while minimised, the window can take minutes to go.
                std::thread::spawn(|| {
                    std::thread::sleep(Duration::from_secs(5));
                    std::process::exit(0);
                });
            }
        })
        .on_webview_event(|webview, event| {
            if let WebviewEvent::DragDrop(event) = event {
                dropped::note(webview.app_handle(), event);
            }
        })
        .setup(|app| {
            let args: Vec<String> = std::env::args().collect();
            if args.iter().any(|a| a == QUIT) {
                std::process::exit(0); // there was no Juno to end
            }
            if let Err(err) = add_tray(app.handle()) {
                eprintln!("No tray icon: {err}");
            }
            if dark_marker(app.handle()).is_some_and(|marker| marker.exists()) {
                paint_window(app.handle(), true);
            }
            place::restore(app.handle());
            if !args.iter().any(|a| a == HIDDEN) || app.tray_by_id("juno").is_none() {
                open_window(app.handle());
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
