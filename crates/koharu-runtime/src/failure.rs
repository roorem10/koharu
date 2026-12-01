//! A failure as the interface shows it: its kind, which the interface
//! explains in its own language, over its message.

use std::{error::Error, fmt, io};

use serde::Serialize;

/// What went wrong, as far as the user can act on it.
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, specta::Type)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    /// A model didn't fit in free memory.
    Memory,
    /// A server couldn't be reached.
    Network,
    /// The disk is full.
    Disk,
    /// The system refused access to a file.
    Permission,
    /// A provider has no sign-in or key, or no longer takes it.
    SignIn,
    /// A file isn't one Koharu reads.
    File,
    /// A model's answer wasn't the one asked for.
    Answer,
    /// Anything else, which only its message explains.
    Other,
}

impl Kind {
    /// `error`, known to be of this kind; its message and causes stay its own.
    pub fn of(self, error: impl Into<anyhow::Error>) -> anyhow::Error {
        Tagged {
            kind: self,
            error: error.into(),
        }
        .into()
    }
}

/// An error and the kind its site knows it has.
#[derive(Debug)]
struct Tagged {
    kind: Kind,
    error: anyhow::Error,
}

impl fmt::Display for Tagged {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        self.error.fmt(formatter)
    }
}

impl Error for Tagged {
    fn source(&self) -> Option<&(dyn Error + 'static)> {
        self.error.source()
    }
}

/// A failure's kind and its message with its causes.
#[derive(Clone, Debug, Eq, PartialEq, Serialize, specta::Type)]
pub struct Failure {
    pub kind: Kind,
    pub message: String,
}

impl Failure {
    /// `error` under `message`, which says what failed.
    pub fn new(message: impl fmt::Display, error: &anyhow::Error) -> Self {
        Self {
            kind: kind(error),
            message: format!("{message}: {error:#}"),
        }
    }
}

impl From<&anyhow::Error> for Failure {
    fn from(error: &anyhow::Error) -> Self {
        Self {
            kind: kind(error),
            message: format!("{error:#}"),
        }
    }
}

/// The kind the outermost cause that has one gives `error`: the one its site
/// named, or the one the system's or the connection's error implies.
fn kind(error: &anyhow::Error) -> Kind {
    error
        .chain()
        .find_map(|cause| {
            if let Some(tagged) = cause.downcast_ref::<Tagged>() {
                Some(tagged.kind)
            } else if let Some(error) = cause.downcast_ref::<io::Error>() {
                match error.kind() {
                    io::ErrorKind::StorageFull | io::ErrorKind::QuotaExceeded => Some(Kind::Disk),
                    io::ErrorKind::PermissionDenied => Some(Kind::Permission),
                    io::ErrorKind::OutOfMemory => Some(Kind::Memory),
                    _ => None,
                }
            } else if let Some(error) = cause.downcast_ref::<reqwest::Error>() {
                (error.is_connect() || error.is_timeout()).then_some(Kind::Network)
            } else {
                None
            }
        })
        .unwrap_or(Kind::Other)
}

#[cfg(test)]
mod tests {
    use anyhow::anyhow;

    use super::*;

    #[test]
    fn a_kind_shows_through_context_and_leaves_the_message_alone() {
        let error = Kind::SignIn
            .of(anyhow!("Grok isn't signed in"))
            .context("couldn't list the models");
        assert_eq!(
            Failure::from(&error),
            Failure {
                kind: Kind::SignIn,
                message: "couldn't list the models: Grok isn't signed in".to_owned(),
            }
        );
    }

    #[test]
    fn a_full_disk_is_known_by_its_system_error() {
        let error = anyhow::Error::from(io::Error::from(io::ErrorKind::StorageFull))
            .context("couldn't write the page");
        assert_eq!(Failure::from(&error).kind, Kind::Disk);
        assert_eq!(Failure::from(&anyhow!("no page")).kind, Kind::Other);
    }
}
