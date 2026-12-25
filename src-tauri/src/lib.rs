use std::path::PathBuf;
use std::sync::Mutex;

use tauri::window::Color;
use tauri::{Manager, RunEvent, State};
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
        .invoke_handler(tauri::generate_handler![restart_sidecar, sidecar_token, remember_theme])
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
            // Dropping the child closes its stdin, which tells the sidecar to free the
            // GPU, remove its temporary files and exit. Killing it would skip all that.
            if let RunEvent::Exit = event {
                let state = app_handle.state::<SidecarState>();
                let child = state.0.lock().unwrap().take();
                drop(child);
            }
        });
}
