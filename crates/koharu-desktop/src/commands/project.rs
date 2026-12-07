//! The projects folder and the open project.

use std::sync::Arc;

use tauri::State;

use super::Result;
use crate::{app::App, library};

#[tauri::command]
#[specta::specta]
pub fn list_projects(app: State<'_, Arc<App>>) -> Result<Vec<String>> {
    Ok(app.library.list()?)
}

/// Creates a project and opens it.
#[tauri::command]
#[specta::specta]
pub async fn create(app: State<'_, Arc<App>>, name: String) -> Result<()> {
    let app = Arc::clone(&app);
    Ok(tokio::task::spawn_blocking(move || {
        let session = app.library.create(&name)?;
        app.open(name, session)
    })
    .await??)
}

#[tauri::command]
#[specta::specta]
pub async fn open(app: State<'_, Arc<App>>, name: String) -> Result<()> {
    let app = Arc::clone(&app);
    Ok(tokio::task::spawn_blocking(move || {
        let session = app.library.open(&name)?;
        app.open(name, session)
    })
    .await??)
}

/// Deletes a project, closing it first if it's the open one.
#[tauri::command]
#[specta::specta]
pub fn delete_project(app: State<'_, Arc<App>>, name: String) -> Result<()> {
    if app
        .project
        .lock()
        .as_ref()
        .is_some_and(|project| project.name == name)
    {
        app.close();
    }
    Ok(app.library.delete(&name)?)
}

/// Renames the project `name` to `to` in the folder its file is in. The open
/// project stays open, keeping its history, and a run on it goes on.
#[tauri::command]
#[specta::specta]
pub async fn rename_project(app: State<'_, Arc<App>>, name: String, to: String) -> Result<()> {
    let app = Arc::clone(&app);
    Ok(tokio::task::spawn_blocking(move || {
        let open = app
            .project
            .lock()
            .as_ref()
            .filter(|project| project.name == name)
            .map(|project| Arc::clone(&project.session));
        let Some(session) = open else {
            return app.library.rename(&name, &to);
        };
        library::rename(&mut session.lock(), &to)?;
        if let Some(project) = app
            .project
            .lock()
            .as_mut()
            .filter(|project| Arc::ptr_eq(&project.session, &session))
        {
            project.name = to;
        }
        anyhow::Ok(())
    })
    .await??)
}

#[tauri::command]
#[specta::specta]
pub fn close(app: State<'_, Arc<App>>) {
    app.close();
}

/// The open project's name, for an interface that loaded after it opened.
#[tauri::command]
#[specta::specta]
pub fn get_open_project(app: State<'_, Arc<App>>) -> Option<String> {
    app.project
        .lock()
        .as_ref()
        .map(|project| project.name.clone())
}
