use koharu_ml::hayai_ocr::HayaiOcr;
use koharu_runtime::{Device, Library};
use serde::{Deserialize, Serialize};
use strum::{Display, VariantArray};

use super::paddle_ocr_vl::PaddleOcrVl;

/// The recognizers, by id in the section and by name.
#[derive(
    Clone, Copy, Debug, Default, Display, Eq, Hash, PartialEq, Serialize, Deserialize, VariantArray,
)]
#[serde(rename_all = "kebab-case")]
#[derive(specta::Type)]
pub enum Recognizer {
    #[default]
    #[strum(to_string = "Hayai OCR")]
    HayaiOcr,
    #[strum(to_string = "PaddleOCR-VL")]
    PaddleOcrVl,
}

impl Recognizer {
    /// What runs it on the device.
    pub(crate) fn library(self) -> Library {
        match self {
            Self::HayaiOcr => Library::Torch,
            Self::PaddleOcrVl => Library::Ggml,
        }
    }
}

/// A recognizer, loaded.
pub(super) enum Model {
    /// The one on libtorch, which reads on the GPU thread.
    HayaiOcr(Box<HayaiOcr>),
    /// The one on llama.cpp, which reads on a thread of its own.
    PaddleOcrVl(PaddleOcrVl),
}

pub(super) async fn load(model: Recognizer, device: &'static Device) -> anyhow::Result<Model> {
    Ok(match model {
        Recognizer::HayaiOcr => Model::HayaiOcr(Box::new(HayaiOcr::load(device).await?)),
        Recognizer::PaddleOcrVl => Model::PaddleOcrVl(PaddleOcrVl::load().await?),
    })
}
