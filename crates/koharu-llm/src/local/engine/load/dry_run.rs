//! Measurement only: what llama.cpp reserves on this machine's GPU for every
//! model of the catalog, as today and with a context's outputs limited to the
//! ones the engine reads, without a model's weights. Each model is its file's
//! header, its tokenizer left out, at the file's real length, and a load with
//! `no_alloc` simulates its allocations, as llama.cpp's own fit does.
//!
//! `KOHARU_DRY_RUN_OUT=<file> cargo test -p koharu-llm --release dry_run --
//! --ignored --nocapture`
//!
//! - `KOHARU_DRY_RUN_OTHERS`: what a run's other models hold, in MiB, a list
//!   to try each of; 0 on its own unless set.
//! - `KOHARU_DRY_RUN_ONLY`: only the models whose id holds this.
//! - `KOHARU_DRY_RUN_DIR`: where the placeholders go, one model's at a time.
//! - `KOHARU_TEST_LLAMA`: a folder of llama.cpp's libraries to run on the CPU
//!   with, in place of the best GPU as the app starts it.

use std::{
    ffi::{CStr, CString, c_char, c_void},
    path::{Path, PathBuf},
    process::Command,
    ptr,
    sync::Mutex,
    time::Instant,
};

use koharu_llama::{gguf::GgufContext, speculative::MtpSpeculativeParams};
use koharu_llama_sys as sys;
use koharu_runtime::{Backend, Device};
use serde_json::{Value, json};

use super::{MARGIN, MIN_CONTEXT, backend, batch_size};
use crate::{OCR, local::Size, local::catalog};

static LOG: Mutex<String> = Mutex::new(String::new());

unsafe extern "C" fn log(_: sys::ggml_log_level, text: *const c_char, _: *mut c_void) {
    let text = unsafe { CStr::from_ptr(text) }.to_string_lossy();
    LOG.lock().expect("no log line panics").push_str(&text);
}

/// The lines about memory logged since the last call.
fn logged() -> Vec<String> {
    let log = std::mem::take(&mut *LOG.lock().expect("no log line panics"));
    log.lines()
        .filter(|line| {
            ["buffer size", "offloaded", "error", "failed"]
                .iter()
                .any(|part| line.contains(part))
        })
        .map(str::to_owned)
        .collect()
}

/// The compute buffers a context's log names, in MiB.
fn compute(row: &Value, part: &str) -> Vec<(String, f64)> {
    let lines = row[part].as_array().map(Vec::as_slice).unwrap_or_default();
    lines
        .iter()
        .filter_map(|line| {
            let (name, size) = line
                .as_str()?
                .split_once("sched_reserve:")?
                .1
                .split_once(" compute buffer size =")?;
            let size = size.trim().trim_end_matches("MiB").trim().parse().ok()?;
            Some((name.trim().to_owned(), size))
        })
        .collect()
}

fn device(runtime: &tokio::runtime::Runtime) -> &'static Device {
    let Ok(folder) = std::env::var("KOHARU_TEST_LLAMA") else {
        return runtime
            .block_on(koharu_runtime::device())
            .expect("the GPU starts");
    };
    let folder = PathBuf::from(folder);
    let library = |name: &str| {
        let (prefix, suffix) = (std::env::consts::DLL_PREFIX, std::env::consts::DLL_SUFFIX);
        folder.join(format!("{prefix}{name}{suffix}"))
    };
    let (llama, mtmd, common) = (library("llama"), library("mtmd"), library("llama-common"));
    sys::load(&[&llama, &mtmd, &common]).expect("llama.cpp loads");
    Box::leak(Box::new(Device {
        name: "CPU".to_owned(),
        index: 0,
        description: "CPU".to_owned(),
        backend: Backend::Cpu,
        integrated: true,
    }))
}

/// A file that starts with `head` and holds nothing after it.
fn placeholder(path: &Path, head: &[u8], size: u64) {
    fs_err::write(path, head).expect("the placeholder writes");
    if cfg!(windows) {
        // NTFS otherwise sets the whole length aside on the disk.
        let _ = Command::new("fsutil")
            .args(["sparse", "setflag"])
            .arg(path)
            .output();
    }
    fs_err::OpenOptions::new()
        .write(true)
        .open(path)
        .expect("the placeholder opens")
        .set_len(size)
        .expect("the disk has room for the placeholder");
}

/// What a load of the model at `path` reserves, fitted as `fit` does it beside
/// `others` MiB of other models: as today, or with the outputs `limited`.
unsafe fn reserve(
    path: &CStr,
    device: &Device,
    context: u32,
    n_ubatch: u32,
    others: usize,
    limited: bool,
) -> Value {
    let size = Size {
        sequences: 1,
        context,
        images: false,
    };
    unsafe {
        let mut devices = [sys::ggml_backend_dev_get(device.index), ptr::null_mut()];
        let mut split = vec![0f32; sys::llama_max_devices()];
        let mut overrides = vec![
            sys::llama_model_tensor_buft_override {
                pattern: ptr::null(),
                buft: ptr::null_mut(),
            };
            sys::llama_max_tensor_buft_overrides() + 1
        ];
        let mut margins = vec![MARGIN as usize + (others << 20); sys::llama_max_devices()];

        let mut model = sys::llama_model_default_params();
        model.devices = devices.as_mut_ptr();
        model.load_mtp = true;
        let mut params = sys::llama_context_default_params();
        params.n_ctx = 0;
        params.n_seq_max = size.sequences;
        params.kv_unified = false;
        params.swa_full = false;
        params.n_batch = batch_size(size) as u32;
        params.n_ubatch = params.n_batch.min(512);
        params.n_threads = num_cpus::get_physical().min(8) as i32;
        params.n_threads_batch = params.n_threads;
        if limited {
            params.n_outputs_max = size.sequences;
        }
        logged();
        let status = sys::llama_rs_fit_params(
            path.as_ptr(),
            &raw mut model,
            &raw mut params,
            split.as_mut_ptr(),
            overrides.as_mut_ptr(),
            margins.as_mut_ptr(),
            MIN_CONTEXT.min(size.context),
            ptr::null(),
            sys::GGML_LOG_LEVEL_WARN,
        );
        // Fit puts back the logger it found.
        sys::llama_log_set(Some(log), ptr::null_mut());
        if status != 0 {
            return json!({ "fit": status, "log": logged() });
        }
        model.tensor_split = split.as_ptr();
        model.tensor_buft_overrides = overrides.as_ptr();
        model.no_alloc = true;
        model.load_mode = sys::LLAMA_LOAD_MODE_NONE;
        let loaded = sys::llama_model_load_from_file(path.as_ptr(), model);
        if loaded.is_null() {
            return json!({ "fit": status, "log": logged() });
        }
        let layers = sys::llama_model_n_layer(loaded);
        let projection = format!("blk.{layers}.nextn.eh_proj.weight");
        let drafts = sys::llama_model_n_layer_nextn(loaded) > 0
            && GgufContext::from_file(Path::new(path.to_str().expect("a UTF-8 path")))
                .is_some_and(|gguf| gguf.find_tensor(&projection) >= 0);
        let load = logged();

        params.n_ctx = params.n_ctx.min(size.context);
        params.n_ubatch = n_ubatch;
        let mut target = params;
        if drafts {
            let guessed = MtpSpeculativeParams::default().n_max as u32;
            target.n_rs_seq = guessed;
            if limited {
                target.n_outputs_max = 1 + guessed;
            }
        }
        let target = sys::llama_init_from_model(loaded, target);
        let mut row = json!({
            "fit": status,
            "layers": layers,
            "gpu_layers": model.n_gpu_layers,
            "overrides": overrides.iter().take_while(|over| !over.pattern.is_null()).count(),
            "context": params.n_ctx,
            "drafts": drafts,
            "load": load,
        });
        if target.is_null() {
            row["target"] = json!(logged());
        } else {
            row["target"] = json!(logged());
            if drafts {
                params.ctx_type = sys::LLAMA_CONTEXT_TYPE_MTP;
                params.n_outputs_max = 1;
                params.n_outputs_max_per_seq = 1;
                params.ctx_other = target;
                let draft = sys::llama_init_from_model(loaded, params);
                row["draft"] = json!(logged());
                if !draft.is_null() {
                    sys::llama_free(draft);
                }
            }
            sys::llama_free(target);
        }
        sys::llama_model_free(loaded);
        row
    }
}

#[test]
#[ignore = "runs on the machine's GPU"]
fn dry_run() {
    let started = Instant::now();
    let runtime = tokio::runtime::Runtime::new().expect("a runtime starts");
    let device = device(&runtime);
    backend().expect("llama.cpp starts");
    unsafe { sys::llama_log_set(Some(log), ptr::null_mut()) };
    let memory = device.memory();
    println!(
        "{}: {} of {} MiB free",
        device.description,
        memory.free >> 20,
        memory.total >> 20
    );
    let others: Vec<usize> = std::env::var("KOHARU_DRY_RUN_OTHERS")
        .unwrap_or_else(|_| "0".to_owned())
        .split(',')
        .map(|others| others.trim().parse().expect("MiB"))
        .collect();
    let only = std::env::var("KOHARU_DRY_RUN_ONLY").unwrap_or_default();
    let heads = Path::new(env!("CARGO_MANIFEST_DIR")).join("src/local/engine/load/dry_run");
    let sizes = fs_err::read_to_string(heads.join("sizes.tsv")).expect("the sizes read");
    let folder =
        std::env::var_os("KOHARU_DRY_RUN_DIR").map_or_else(std::env::temp_dir, PathBuf::from);
    let folder = tempfile::tempdir_in(folder).expect("a folder for the placeholders");

    let mut rows = Vec::new();
    for entry in catalog::MODELS
        .iter()
        .filter(|entry| entry.id.contains(&only))
    {
        let clock = Instant::now();
        let files: Vec<PathBuf> = entry.quantizations[0]
            .files()
            .map(|file| {
                let name = file.rsplit('/').next().expect("a file has a name");
                let size = sizes
                    .lines()
                    .find_map(|line| {
                        let mut parts = line.split('\t');
                        (parts.next() == Some(entry.id) && parts.next() == Some(name))
                            .then(|| parts.nth(1)?.parse().ok())?
                    })
                    .expect("the file has a size");
                let head = fs_err::read(heads.join(entry.id).join(format!("{name}.head")))
                    .expect("the file has a header");
                let path = folder.path().join(name);
                placeholder(&path, &head, size);
                path
            })
            .collect();
        let path = CString::new(files[0].to_str().expect("a UTF-8 path")).expect("no NUL");
        let context = if entry.kind == Some(OCR) {
            4096
        } else {
            32_768
        };
        // An image Gemma 4 decodes must fit in one micro-batch.
        let batches: &[u32] = if entry.id.starts_with("gemma4") {
            &[512, 2048]
        } else {
            &[512]
        };
        for &n_ubatch in batches {
            for &others in &others {
                for limited in [false, true] {
                    let mut row =
                        unsafe { reserve(&path, device, context, n_ubatch, others, limited) };
                    row["id"] = json!(entry.id);
                    row["n_ubatch"] = json!(n_ubatch);
                    row["others"] = json!(others);
                    row["limited"] = json!(limited);
                    println!(
                        "{} | {n_ubatch} | {others} | {} | {} of {} layers, {} moved | context {} | target {:?} | draft {:?}",
                        entry.id,
                        if limited { "change" } else { "today" },
                        row["gpu_layers"],
                        row["layers"],
                        row["overrides"],
                        row["context"],
                        compute(&row, "target"),
                        compute(&row, "draft"),
                    );
                    rows.push(row);
                }
            }
        }
        for file in files {
            fs_err::remove_file(file).expect("the placeholder goes");
        }
        println!("{} took {:.1} s", entry.id, clock.elapsed().as_secs_f64());
    }
    if let Some(out) = std::env::var_os("KOHARU_DRY_RUN_OUT") {
        let report = json!({
            "device": device.description,
            "free": memory.free >> 20,
            "total": memory.total >> 20,
            "rows": rows,
        });
        fs_err::write(
            out,
            serde_json::to_vec_pretty(&report).expect("the report is JSON"),
        )
        .expect("the report writes");
    }
    // The figures alone: the GPU's compute buffer in MiB as today and with the
    // limit, the draft context's after a plus; the layers on the GPU and the
    // tensors moved off it where the model doesn't fit whole, and the context
    // where it isn't. Models with the same figures share a line.
    println!(
        "SHORT {}, {} MiB free",
        device.description,
        memory.free >> 20
    );
    let mut lines: Vec<(String, Vec<&str>)> = Vec::new();
    for pair in rows.chunks(2) {
        let figure = |row: &Value| {
            let gpu = |part| {
                let buffers = compute(row, part);
                let own = buffers
                    .iter()
                    .find(|(name, _)| !name.contains("CPU") && !name.contains("Host"));
                own.or(buffers.first())
                    .map(|(_, size)| format!("{size:.1}"))
            };
            let mut figure = gpu("target").unwrap_or_else(|| "none".to_owned());
            if let Some(draft) = gpu("draft") {
                figure = format!("{figure}+{draft}");
            }
            if row["overrides"] != 0 || row["gpu_layers"].as_i64().is_some_and(|layers| layers >= 0)
            {
                figure = format!(
                    "{figure} L{}/{}m{}",
                    row["gpu_layers"], row["layers"], row["overrides"]
                );
            }
            if row["context"] != 32_768 {
                figure = format!("{figure} c{}", row["context"]);
            }
            figure
        };
        let line = format!(
            "u{} o{}: {} > {}",
            pair[0]["n_ubatch"],
            pair[0]["others"],
            figure(&pair[0]),
            figure(&pair[1]),
        );
        let id = pair[0]["id"].as_str().unwrap_or_default();
        match lines.iter_mut().find(|(same, _)| *same == line) {
            Some((_, ids)) => ids.push(id),
            None => lines.push((line, vec![id])),
        }
    }
    for (line, ids) in lines {
        println!("{line} = {}", ids.join(" "));
    }
    println!("took {:.0} s", started.elapsed().as_secs_f64());
}
