//! Files the user drops on the window. The page may read those, and no others.

use std::path::PathBuf;
use std::sync::Mutex;

use tauri::ipc::Response;
use tauri::{DragDropEvent, Manager, State};

const MOST_BYTES: u64 = 60_000_000;

#[derive(Default)]
pub struct Dropped(Mutex<Vec<PathBuf>>);

#[derive(serde::Serialize)]
pub struct Item {
    path: String,
    name: String,
    folder: bool,
}

pub fn note(app: &tauri::AppHandle, event: &DragDropEvent) {
    if let DragDropEvent::Drop { paths, .. } = event {
        *app.state::<Dropped>().0.lock().unwrap() = paths.clone();
    }
}

#[tauri::command]
pub fn dropped(state: State<'_, Dropped>) -> Vec<Item> {
    let paths = state.0.lock().unwrap();
    paths
        .iter()
        .map(|p| Item {
            path: p.to_string_lossy().into_owned(),
            name: p.file_name().unwrap_or(p.as_os_str()).to_string_lossy().into_owned(),
            folder: p.is_dir(),
        })
        .collect()
}

#[tauri::command]
pub async fn read_dropped(state: State<'_, Dropped>, path: String) -> Result<Response, String> {
    let path = PathBuf::from(path);
    if !state.0.lock().unwrap().contains(&path) {
        return Err("That file wasn't dropped here.".into());
    }
    let size = std::fs::metadata(&path).map_err(|_| "Couldn't open this file.")?.len();
    if size > MOST_BYTES {
        return Err("This file is too big. The limit is 60 MB.".into());
    }
    std::fs::read(&path).map(Response::new).map_err(|_| "Couldn't open this file.".into())
}
