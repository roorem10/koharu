//! The projects the start view lists: `.khr` files in one folder.

use std::{
    path::{Path, PathBuf},
    time::SystemTime,
};

use anyhow::{Context as _, Result, bail, ensure};
use koharu_renderer::RendererConfig;
use koharu_scene::{EXTENSION, Meta, Session};
use sanitize_filename::OptionsForCheck;

/// The projects folder.
pub struct Library {
    root: PathBuf,
}

impl Library {
    pub fn new(root: PathBuf) -> Result<Self> {
        fs_err::create_dir_all(&root)?;
        Ok(Self { root })
    }

    /// The projects' names, the last changed first; two changed at once in
    /// name order, numbers by value.
    pub fn list(&self) -> Result<Vec<String>> {
        let mut projects: Vec<(Option<SystemTime>, String)> = fs_err::read_dir(&self.root)?
            .filter_map(|entry| entry.ok())
            .filter(|entry| entry.file_type().is_ok_and(|kind| kind.is_file()))
            .filter_map(|entry| {
                let path = entry.path();
                let name = path
                    .extension()
                    .is_some_and(|extension| extension.eq_ignore_ascii_case(EXTENSION))
                    .then(|| Some(path.file_stem()?.to_str()?.to_owned()))
                    .flatten()?;
                let changed = entry.metadata().and_then(|metadata| metadata.modified());
                Some((changed.ok(), name))
            })
            .collect();
        projects.sort_by(|(a_changed, a), (b_changed, b)| {
            b_changed
                .cmp(a_changed)
                .then_with(|| alphanumeric_sort::compare_str(a, b))
        });
        Ok(projects.into_iter().map(|(_, name)| name).collect())
    }

    pub fn create(&self, name: &str) -> Result<Session> {
        let path = self.path(name)?;
        if path.exists() {
            bail!("a project named {name:?} already exists");
        }
        Session::create(&path, preferred()?)
            .with_context(|| format!("failed to create {}", path.display()))
    }

    pub fn open(&self, name: &str) -> Result<Session> {
        self.load(&self.path(name)?)
    }

    /// The project file at `path`, in this folder or not.
    pub fn load(&self, path: &Path) -> Result<Session> {
        Session::open(path, preferred()?)
            .with_context(|| format!("failed to open {}", path.display()))
    }

    /// The project `name`, created when there's none.
    pub fn open_or_create(&self, name: &str) -> Result<Session> {
        if self.path(name)?.exists() {
            self.open(name)
        } else {
            self.create(name)
        }
    }

    /// Moves a project, with the journals SQLite left beside it, to the
    /// Recycle Bin, the Trash on macOS, or the desktop's trash on Linux, where
    /// it can be restored. `for_good` deletes them instead, for a project the
    /// trash can't take, as on a drive with no Recycle Bin.
    pub fn delete(&self, name: &str, for_good: bool) -> Result<()> {
        let path = self.path(name)?;
        if for_good {
            return Session::remove(&path)
                .with_context(|| format!("failed to delete {}", path.display()));
        }
        let files = Session::files(&path);
        // Through NSFileManager, because Finder's AppleScript, the crate's
        // default, needs the user's permission for Koharu to control Finder.
        #[cfg(target_os = "macos")]
        let moved = {
            use trash::macos::{DeleteMethod, TrashContextExtMacos as _};
            let mut trash = trash::TrashContext::default();
            trash.set_delete_method(DeleteMethod::NsFileManager);
            trash.delete_all(files)
        };
        #[cfg(not(target_os = "macos"))]
        let moved = trash::delete_all(files);
        moved.with_context(|| format!("failed to move {} to the trash", path.display()))
    }

    /// A project's file, for a name that is a file name on every platform.
    fn path(&self, name: &str) -> Result<PathBuf> {
        ensure!(!name.trim().is_empty(), "a project name can't be empty");
        let options = OptionsForCheck {
            windows: true,
            truncate: true,
        };
        ensure!(
            sanitize_filename::is_sanitized_with_options(name, options),
            "{name:?} can't be a file name"
        );
        Ok(self.root.join(format!("{name}.{EXTENSION}")))
    }
}

/// What a new project holds, and a file from before projects held their own
/// styles takes: Preferences' styles, as a new InDesign document takes the
/// styles made with none open.
fn preferred() -> Result<Meta> {
    let config: RendererConfig = koharu_config::get()?;
    let mut meta = Meta::default();
    for (kernel, faces) in config.styles {
        meta.styles.insert(kernel, faces.into_iter().collect());
    }
    Ok(meta)
}
