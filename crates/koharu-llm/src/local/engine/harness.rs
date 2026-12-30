//! Measurement only: a translation-shaped conversation through a real model,
//! once a token a pass and once with forced tokens batched, to compare the
//! replies token for token and count the passes each took.
//!
//! `KOHARU_TEST_LLAMA=<folder of llama.cpp's libraries> KOHARU_TEST_GGUF=<model>
//! cargo test -p koharu-llm --release forced -- --ignored --nocapture`

use std::{
    path::PathBuf,
    sync::{atomic::Ordering, mpsc},
    time::Instant,
};

use koharu_runtime::{Backend, Device};
use serde_json::{Value, json};

use super::{
    FORCED, FORCED_DRAFTED, Files, Job, MARGINS, OUTPUTS, REPLIES, SNAPSHOTS, Stats, Step, serve,
};
use crate::local::{Sampling, Size, template::Rendering};

const SYSTEM: &str = "Translate the manga text in each message into English. Each message is a page's texts as a JSON object, numbered in reading order: translate only the values, and never alter the structure or the keys. Output only the translated JSON, without any explanation.";

/// Pages of made-up dialogue, a text a string.
const PAGES: &[&[&str]] = &[
    &[
        "おはよう、ユキ!",
        "…おはよう。今日は早いね",
        "だって今日は文化祭の準備でしょ?",
        "あっ",
        "忘れてた…!",
    ],
    &[
        "ガラッ",
        "遅いぞ、二人とも",
        "すみません、先輩!ユキが寝坊して…",
        "してない!",
        "まあいい。看板の色塗りを頼む。ペンキは倉庫にあるはずだ",
        "はーい",
    ],
    &[
        "倉庫って、あの古い建物?",
        "そう。幽霊が出るって噂の",
        "やめてよ…そういうの苦手なんだから",
        "ギィィ…",
        "ひっ",
        "ただの風だよ。ほら、行くよ",
    ],
    &[
        "暗いな…電気はどこだ",
        "カチッ",
        "あれ?つかない",
        "懐中電灯ならあるよ。防災バッグに入れておいたの",
        "さすがユキ、準備がいいね",
        "…今、何か動かなかった?",
        "え?",
    ],
    &[
        "ドン!",
        "きゃああああ!",
        "落ち着け!猫だ!ただの猫だって!",
        "にゃー",
        "…猫?",
        "首輪をしてる。誰かの飼い猫かな",
    ],
    &[
        "この子、文化祭の間うちのクラスで預かれないかな",
        "先生に聞いてみないとわからないけど、きっと人気者になるよ",
        "名前は?",
        "ペンキ",
        "安直すぎる",
        "にゃ",
        "ほら、気に入ったって",
    ],
    &[
        "それで、肝心のペンキは見つかったのか?",
        "あ",
        "……",
        "お前たち、何をしに行ったんだ",
        "猫を拾いに…?",
        "はぁ…もう一度行ってこい。今度は猫を置いてな",
    ],
    &[
        "三日後",
        "すごい人だね…!",
        "看板、間に合ってよかった。あの時はどうなることかと思ったけど",
        "ペンキのおかげだよ",
        "どっちの?",
        "両方!",
        "にゃー",
        "いらっしゃいませ!二年三組の喫茶店へようこそ!",
    ],
];

/// The pages to translate: `KOHARU_TEST_PAGES_FILE`, a JSON array of pages,
/// each an array of texts, or the made-up ones; `KOHARU_TEST_PAGES` of them,
/// from the first again once they run out.
fn pages() -> Vec<Vec<String>> {
    let all: Vec<Vec<String>> = match std::env::var_os("KOHARU_TEST_PAGES_FILE") {
        Some(path) => serde_json::from_slice(&std::fs::read(path).expect("the pages file reads"))
            .expect("the pages file is an array of arrays of texts"),
        None => PAGES
            .iter()
            .map(|page| page.iter().map(|text| (*text).to_owned()).collect())
            .collect(),
    };
    let count = std::env::var("KOHARU_TEST_PAGES")
        .ok()
        .and_then(|pages| pages.parse().ok())
        .unwrap_or(all.len());
    all.iter().cycle().take(count).cloned().collect()
}

struct Loaded {
    jobs: mpsc::Sender<Job>,
    template: crate::local::template::Template,
}

/// What every run loads, and where.
#[derive(Clone)]
struct Setup {
    model: PathBuf,
    projector: Option<PathBuf>,
    device: &'static Device,
}

/// The model and the device the environment names. `KOHARU_TEST_DEVICE=best`
/// starts the best GPU as the app does, with the libraries it downloads;
/// otherwise the CPU runs llama.cpp's libraries in the `KOHARU_TEST_LLAMA`
/// folder. `KOHARU_TEST_MODEL` is a catalog model's id, fetched as the app
/// fetches it, with its projector when `KOHARU_TEST_VISION` is set;
/// otherwise `KOHARU_TEST_GGUF` is a model's file and `KOHARU_TEST_PROJECTOR`
/// its projector's.
fn setup() -> Setup {
    let runtime = Box::leak(Box::new(
        tokio::runtime::Runtime::new().expect("a runtime starts"),
    ));
    let device: &'static Device = if std::env::var("KOHARU_TEST_DEVICE")
        .is_ok_and(|value| value == "best")
    {
        runtime
            .block_on(koharu_runtime::device())
            .expect("the GPU starts")
    } else {
        let folder = PathBuf::from(std::env::var("KOHARU_TEST_LLAMA").expect("KOHARU_TEST_LLAMA"));
        let library = |name: &str| {
            let (prefix, suffix) = (std::env::consts::DLL_PREFIX, std::env::consts::DLL_SUFFIX);
            folder.join(format!("{prefix}{name}{suffix}"))
        };
        let (llama, mtmd, common) = (library("llama"), library("mtmd"), library("llama-common"));
        koharu_llama_sys::load(&[&llama, &mtmd, &common]).expect("llama.cpp loads");
        Box::leak(Box::new(Device {
            name: "CPU".to_owned(),
            index: 0,
            description: "CPU".to_owned(),
            backend: Backend::Cpu,
            integrated: true,
        }))
    };
    let (model, projector) = match std::env::var("KOHARU_TEST_MODEL") {
        Ok(id) => runtime.block_on(async {
            let (id, quantization) = match id.split_once(':') {
                Some((id, quantization)) => (id, Some(quantization)),
                None => (id.as_str(), None),
            };
            let entry = crate::local::catalog::entry(id).expect("the catalog has the model");
            let quantization = entry
                .quantization(quantization)
                .expect("the model has the quantization");
            for part in quantization.parts {
                entry
                    .repository
                    .resolve([*part])
                    .await
                    .expect("the model's part downloads");
            }
            let [model] = entry
                .repository
                .resolve([quantization.file])
                .await
                .expect("the model downloads");
            let projector = match entry
                .projector
                .filter(|_| std::env::var_os("KOHARU_TEST_VISION").is_some())
            {
                Some(projector) => {
                    let [projector] = entry
                        .repository
                        .resolve([projector])
                        .await
                        .expect("the projector downloads");
                    Some(projector)
                }
                None => None,
            };
            (model, projector)
        }),
        Err(_) => (
            PathBuf::from(std::env::var("KOHARU_TEST_GGUF").expect("KOHARU_TEST_GGUF")),
            std::env::var_os("KOHARU_TEST_PROJECTOR").map(PathBuf::from),
        ),
    };
    Setup {
        model,
        projector,
        device,
    }
}

fn start(setup: &Setup) -> Loaded {
    let Setup {
        model,
        projector,
        device,
    } = setup.clone();
    // A projector loads with the model, as for a request that sends images.
    let images = projector.is_some();
    let files = Files {
        model,
        projector,
        device,
        template: None,
    };
    let size = Size {
        sequences: 1,
        context: std::env::var("KOHARU_TEST_CONTEXT")
            .ok()
            .and_then(|context| context.parse().ok())
            .unwrap_or(8192),
        images,
    };
    let (jobs, queue) = mpsc::channel();
    let (ready, loaded) = mpsc::sync_channel(1);
    std::thread::spawn(move || serve(files, size, ready, queue));
    let loaded = loaded
        .recv()
        .expect("the model's thread stopped")
        .expect("the model loads");
    Loaded {
        jobs,
        template: loaded.template,
    }
}

fn keys(count: usize) -> Vec<String> {
    let width = count.to_string().len() + 1;
    (1..=count)
        .map(|number| format!("{number:0width$}"))
        .collect()
}

fn schema(keys: &[String]) -> String {
    let properties: serde_json::Map<String, Value> = keys
        .iter()
        .map(|key| (key.clone(), json!({"type": "string"})))
        .collect();
    json!({
        "type": "object",
        "properties": properties,
        "required": keys,
        "additionalProperties": false,
        "x-guidance": {
            "item_separator": ", ",
            "key_separator": ": ",
            "whitespace_flexible": false,
        },
    })
    .to_string()
}

fn number<T: std::str::FromStr>(name: &str) -> Option<T> {
    std::env::var(name)
        .ok()
        .and_then(|value| value.parse().ok())
}

/// How replies pick their tokens: greedy, or the settings `KOHARU_TEST_TEMPERATURE`,
/// `KOHARU_TEST_TOP_K`, `KOHARU_TEST_TOP_P`, `KOHARU_TEST_MIN_P` and
/// `KOHARU_TEST_REPEAT` give, as a catalog entry's do, with `seed` in place
/// of a random one, to compare two runs.
fn sampling(seed: u64) -> Sampling {
    let temperature = number("KOHARU_TEST_TEMPERATURE").unwrap_or(0.0);
    Sampling {
        temperature: Some(temperature),
        max_tokens: Some(1024),
        top_k: number("KOHARU_TEST_TOP_K"),
        top_p: number("KOHARU_TEST_TOP_P"),
        min_p: number("KOHARU_TEST_MIN_P"),
        repeat_penalty: number("KOHARU_TEST_REPEAT"),
        seed: (temperature > 0.0).then_some(seed),
        ..Sampling::default()
    }
}

/// One conversation's replies, what each cost, each pick's margins, and how
/// long it all took.
struct Run {
    mode: String,
    replies: Vec<String>,
    stats: Vec<Stats>,
    margins: Vec<Vec<[f32; 3]>>,
    took: f64,
}

/// The conversation, a page a turn with the pages before it as history; each
/// reply's text and cost. `mode` is how it decodes, 0 a token a pass, 1 forced
/// tokens batched, 2 a token a pass with a recurrent state's snapshots kept,
/// 3 a token a pass with graphs reserved for the outputs a decode asks for,
/// 4 both 1 and 3, 5 a drafting model given its grammar's forced runs in
/// place of guesses, 6 both 5 and 3, 7 as 5 with a run cut to a draft's
/// length, 8 both 7 and 3, then an `f` to take the first run's
/// replies as its history, and after an `@` the seed it samples with. With `reference`, the
/// history holds those replies in place of its own, so each page is asked
/// after the same pages.
fn converse(setup: &Setup, mode: &str, reference: Option<&[String]>) -> Run {
    let (way, seed) = mode.split_once('@').unwrap_or((mode, "1"));
    let way = way.trim_end_matches('f');
    let seed = seed.parse().expect("a seed is a number");
    FORCED.store(matches!(way, "1" | "4"), Ordering::Relaxed);
    SNAPSHOTS.store(way == "2", Ordering::Relaxed);
    OUTPUTS.store(matches!(way, "3" | "4" | "6" | "8"), Ordering::Relaxed);
    FORCED_DRAFTED.store(
        match way {
            "5" | "6" => super::FORCED_MOST,
            "7" | "8" => super::MtpSpeculativeParams::default().n_max as usize,
            _ => 0,
        },
        Ordering::Relaxed,
    );
    REPLIES.lock().unwrap().clear();
    MARGINS.lock().unwrap().clear();
    let loaded = start(setup);
    let mut messages = vec![json!({"role": "system", "content": SYSTEM})];
    let mut replies = Vec::new();
    let mut margins = Vec::new();
    // `KOHARU_TEST_RESET` starts the conversation again every so many pages,
    // as a history longer than the context can't be sent.
    let reset: Option<usize> = number("KOHARU_TEST_RESET");
    // What the template gets as `target_lang`, as the app names English.
    let target = std::env::var("KOHARU_TEST_TARGET").unwrap_or_else(|_| "en".to_owned());
    // `KOHARU_TEST_IMAGE` sends that image with each page, which is then
    // asked on its own.
    let image = std::env::var_os("KOHARU_TEST_IMAGE")
        .map(|path| std::fs::read(path).expect("the image reads"));
    // `KOHARU_TEST_HISTORY=0` translates each page on its own, with no page
    // before it.
    let history =
        image.is_none() && std::env::var("KOHARU_TEST_HISTORY").map_or(true, |value| value != "0");
    let began = Instant::now();
    for (at, texts) in pages().iter().enumerate() {
        if !history || reset.is_some_and(|reset| at % reset == 0) {
            messages.truncate(1);
        }
        let keys = keys(texts.len());
        let page: serde_json::Map<String, Value> = keys
            .iter()
            .cloned()
            .zip(texts.iter().map(|text| json!(text)))
            .collect();
        let mut content = format!("{:#}", Value::Object(page));
        if image.is_some() {
            content = format!("{}\n{content}", koharu_llama::mtmd::mtmd_default_marker());
        }
        messages.push(json!({"role": "user", "content": content}));
        let prompt = loaded
            .template
            .render(&Rendering {
                messages: &messages,
                thinking: false,
                target: Some(&target),
                ..Rendering::default()
            })
            .expect("the template renders");
        let (frames, mut steps) = tokio::sync::mpsc::unbounded_channel();
        loaded
            .jobs
            .send(Job {
                prompt,
                images: image.iter().cloned().collect(),
                sampling: sampling(seed),
                schema: Some(schema(&keys)),
                answer_after: None,
                frames,
            })
            .expect("the model's thread runs");
        let mut reply = String::new();
        loop {
            match steps
                .blocking_recv()
                .expect("the reply ends")
                .expect("the reply decodes")
            {
                Step::Text(text) => reply.push_str(&text),
                Step::End { .. } => break,
            }
        }
        margins.push(std::mem::take(&mut *MARGINS.lock().unwrap()));
        let kept = reference.map_or(&reply, |reference| &reference[at]);
        messages.push(json!({"role": "assistant", "content": kept}));
        replies.push(reply);
    }
    let took = began.elapsed().as_secs_f64();
    let stats = std::mem::take(&mut *REPLIES.lock().unwrap());
    Run {
        mode: mode.to_owned(),
        replies,
        stats,
        margins,
        took,
    }
}

#[test]
#[ignore = "needs KOHARU_TEST_LLAMA and KOHARU_TEST_GGUF"]
fn forced_tokens_decode_to_the_same_reply() {
    if std::env::var_os("KOHARU_TEST_LOG").is_some() {
        tracing_subscriber::fmt()
            .with_max_level(tracing::Level::INFO)
            .init();
    }
    let setup = setup();
    let model = setup.model.clone();

    // Which ways to compare, the first against each other; see `converse`.
    // `KOHARU_TEST_HISTORY=first` gives every later run the first's replies
    // as its history.
    let modes = std::env::var("KOHARU_TEST_MODES").unwrap_or_else(|_| "0,1".to_owned());
    let shared = std::env::var("KOHARU_TEST_HISTORY").is_ok_and(|value| value == "first");
    let mut runs: Vec<Run> = Vec::new();
    for mode in modes.split(',') {
        let follows = shared || mode.split('@').next().is_some_and(|way| way.ends_with('f'));
        let reference = runs.first().filter(|_| follows).map(|run| &run.replies[..]);
        let run = converse(&setup, mode, reference);
        runs.push(run);
    }
    // `KOHARU_TEST_OUT` gets every run's replies and costs, for comparing runs
    // of different processes.
    if let Some(path) = std::env::var_os("KOHARU_TEST_OUT") {
        let saved: Vec<Value> = runs
            .iter()
            .map(|run| {
                let costs: Vec<Value> = run
                    .stats
                    .iter()
                    .zip(&run.margins)
                    .map(|(it, margins)| {
                        json!({
                            "prompt_tokens": it.prompt_tokens,
                            "reused": it.reused,
                            "prompt_ms": it.prompt.as_secs_f64() * 1000.0,
                            "output_tokens": it.output_tokens,
                            "passes": it.passes,
                            "batches": it.batches,
                            "drafted": it.drafted,
                            "accepted": it.accepted,
                            "reply_ms": it.reply.as_secs_f64() * 1000.0,
                            "draft_ms": it.draft.as_secs_f64() * 1000.0,
                            "decode_ms": it.decode.as_secs_f64() * 1000.0,
                            "process_ms": it.process.as_secs_f64() * 1000.0,
                            "pick_ms": it.pick.as_secs_f64() * 1000.0,
                            "guessed": it.guessed,
                            "kept": it.kept,
                            "tokens": it.tokens,
                            "margins": margins,
                        })
                    })
                    .collect();
                json!({
                    "mode": run.mode,
                    "seconds": run.took,
                    "replies": run.replies,
                    "costs": costs,
                })
            })
            .collect();
        let saved = json!({
            "model": model,
            "pages": pages(),
            "history": std::env::var("KOHARU_TEST_HISTORY").unwrap_or_default(),
            "temperature": number::<f64>("KOHARU_TEST_TEMPERATURE"),
            "top_k": number::<u32>("KOHARU_TEST_TOP_K"),
            "top_p": number::<f64>("KOHARU_TEST_TOP_P"),
            "min_p": number::<f32>("KOHARU_TEST_MIN_P"),
            "repeat": number::<f32>("KOHARU_TEST_REPEAT"),
            "runs": saved,
        });
        std::fs::write(path, format!("{saved:#}")).expect("the results save");
    }
    let sum = |stats: &[Stats], of: fn(&Stats) -> u32| stats.iter().map(of).sum::<u32>();
    let time = |stats: &[Stats], of: fn(&Stats) -> std::time::Duration| {
        stats
            .iter()
            .map(of)
            .sum::<std::time::Duration>()
            .as_secs_f64()
    };
    let plain = &runs[0];
    if runs.len() == 1 {
        println!(
            "mode {}: passes {}, drafted {}, accepted {}, prompts {:.1} s, replies {:.1} s, conversation {:.1} s",
            plain.mode,
            sum(&plain.stats, |it| it.passes),
            sum(&plain.stats, |it| it.drafted),
            sum(&plain.stats, |it| it.accepted),
            time(&plain.stats, |it| it.prompt),
            time(&plain.stats, |it| it.reply),
            plain.took,
        );
    }
    for other in &runs[1..] {
        let mut same = 0;
        for (page, (plain, batched)) in plain.stats.iter().zip(&other.stats).enumerate() {
            let differs = plain
                .tokens
                .iter()
                .zip(&batched.tokens)
                .position(|(plain, batched)| plain != batched)
                .or((plain.tokens.len() != batched.tokens.len())
                    .then(|| plain.tokens.len().min(batched.tokens.len())));
            same += usize::from(differs.is_none());
            println!(
                "page {:2}: tokens {:3} | passes {:3} -> {:3} | batches {:2}, drafted {:3} -> {:3}, accepted {:3} -> {:3} | prompt {} reused {} -> {} in {:.0} -> {:.0} ms | reply {:.0} ms -> {:.0} ms{}",
                page + 1,
                plain.output_tokens,
                plain.passes,
                batched.passes,
                batched.batches,
                plain.drafted,
                batched.drafted,
                plain.accepted,
                batched.accepted,
                batched.prompt_tokens,
                plain.reused,
                batched.reused,
                plain.prompt.as_secs_f64() * 1000.0,
                batched.prompt.as_secs_f64() * 1000.0,
                plain.reply.as_secs_f64() * 1000.0,
                batched.reply.as_secs_f64() * 1000.0,
                differs.map_or(String::new(), |at| format!("  TOKENS DIFFER from {at}")),
            );
        }
        println!(
            "prompts {:.1} s -> {:.1} s, replies {:.1} s -> {:.1} s",
            time(&plain.stats, |it| it.prompt),
            time(&other.stats, |it| it.prompt),
            time(&plain.stats, |it| it.reply),
            time(&other.stats, |it| it.reply),
        );
        println!(
            "modes {},{}: passes {} -> {}, drafted {} -> {}, accepted {} -> {}, conversation {:.1} s -> {:.1} s, pages the same {} of {}",
            plain.mode,
            other.mode,
            sum(&plain.stats, |it| it.passes),
            sum(&other.stats, |it| it.passes),
            sum(&plain.stats, |it| it.drafted),
            sum(&other.stats, |it| it.drafted),
            sum(&plain.stats, |it| it.accepted),
            sum(&other.stats, |it| it.accepted),
            plain.took,
            other.took,
            same,
            plain.stats.len(),
        );
        if std::env::var_os("KOHARU_TEST_QUIET").is_none() {
            for (plain, batched) in plain.replies.iter().zip(&other.replies) {
                println!("  {plain}");
                if plain != batched {
                    println!("! {batched}");
                }
            }
        }
    }
}

/// Measurement only: how long llama.cpp takes to split a long conversation
/// into tokens, as each page's request does with its whole history.
#[test]
#[ignore = "needs KOHARU_TEST_LLAMA and KOHARU_TEST_GGUF"]
fn tokenizing_a_long_conversation() {
    use koharu_llama::{
        llama_backend::LlamaBackend,
        model::{LlamaModel, params::LlamaModelParams},
    };

    let folder = PathBuf::from(std::env::var("KOHARU_TEST_LLAMA").expect("KOHARU_TEST_LLAMA"));
    let model = PathBuf::from(std::env::var("KOHARU_TEST_GGUF").expect("KOHARU_TEST_GGUF"));
    let library = |name: &str| {
        let (prefix, suffix) = (std::env::consts::DLL_PREFIX, std::env::consts::DLL_SUFFIX);
        folder.join(format!("{prefix}{name}{suffix}"))
    };
    let (llama, mtmd, common) = (library("llama"), library("mtmd"), library("llama-common"));
    koharu_llama_sys::load(&[&llama, &mtmd, &common]).expect("llama.cpp loads");
    let backend = LlamaBackend::init().expect("llama.cpp starts");
    let params = LlamaModelParams::default().with_vocab_only(true);
    let model =
        LlamaModel::load_from_file(&backend, &model, &params).expect("the vocabulary loads");

    for exchanges in [1usize, 10, 25, 50, 100, 150] {
        let mut prompt = format!("<|im_start|>system\n{SYSTEM}<|im_end|>\n");
        for turn in 0..exchanges {
            let texts = PAGES[turn % PAGES.len()];
            let keys = keys(texts.len());
            let page: serde_json::Map<String, Value> = keys
                .iter()
                .cloned()
                .zip(texts.iter().map(|text| json!(text)))
                .collect();
            let answer: serde_json::Map<String, Value> = keys
                .iter()
                .cloned()
                .zip(texts.iter().map(|text| {
                    json!(format!(
                        "That is what she said about it, in {} letters!",
                        text.len()
                    ))
                }))
                .collect();
            prompt.push_str(&format!(
                "<|im_start|>user\n{:#}<|im_end|>\n<|im_start|>assistant\n{}<|im_end|>\n",
                Value::Object(page),
                Value::Object(answer),
            ));
        }
        prompt.push_str("<|im_start|>assistant\n<think>\n\n</think>\n\n");
        let mut best = f64::MAX;
        let mut tokens = 0;
        for _ in 0..3 {
            let began = Instant::now();
            tokens = model.vocab().tokenize(prompt.as_bytes(), true, true).len();
            best = best.min(began.elapsed().as_secs_f64() * 1000.0);
        }
        println!(
            "{exchanges:3} exchanges: {:6} bytes, {tokens:5} tokens, tokenized in {best:.2} ms",
            prompt.len()
        );
    }
}
