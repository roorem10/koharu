//! What a report of a failure needs besides its message: which Koharu on
//! which system, and what its log last said.

use tauri::{AppHandle, Manager as _};
use tauri_plugin_opener::OpenerExt as _;
use tauri_runtime_cef::CefRuntime;

use super::Result;

/// The log's lines a report carries: what led up to a failure, and short
/// enough to paste into an issue.
const LINES: usize = 200;

/// Koharu's version and the system's name over the log's last lines, with the
/// user's home folder written `~`, which keeps their name out of a report.
#[tauri::command]
#[specta::specta]
pub async fn get_report(handle: AppHandle<CefRuntime>) -> Result<String> {
    let package = handle.package_info();
    // Where tauri-plugin-log writes with no file name of its own.
    let log = handle
        .path()
        .app_log_dir()?
        .join(format!("{}.log", package.name));
    let log = String::from_utf8_lossy(&fs_err::tokio::read(log).await?).into_owned();
    let lines: Vec<_> = log.lines().collect();
    let report = format!(
        "Koharu {} on {} {}\n\n{}",
        package.version,
        std::env::consts::OS,
        std::env::consts::ARCH,
        lines[lines.len().saturating_sub(LINES)..].join("\n"),
    );
    Ok(match dirs::home_dir() {
        Some(home) => report.replace(&*home.to_string_lossy(), "~"),
        None => report,
    })
}

/// Shows the folder the log is in, in the system's file manager.
#[tauri::command]
#[specta::specta]
pub async fn open_logs(handle: AppHandle<CefRuntime>) -> Result<()> {
    let folder = handle.path().app_log_dir()?;
    handle
        .opener()
        .open_path(folder.to_string_lossy(), None::<&str>)?;
    Ok(())
}
