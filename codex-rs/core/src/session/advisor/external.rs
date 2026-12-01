use codex_config::advisor::ExternalAdvisorProvider;
use serde::Deserialize;
use serde_json::json;
use std::path::Path;
use std::process::Stdio;
use std::time::Duration;
use std::time::Instant;
use tokio::io::AsyncReadExt;
use tokio::io::AsyncWriteExt;
use tokio::process::Command;

const WORKER: &str = include_str!("../../../../../skills/advisor/scripts/consult.py");
const TIMEOUT: Duration = Duration::from_secs(45);
const MAX_REPLY_BYTES: u64 = 128 * 1024;

#[derive(Debug, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Failure {
    InvalidRequest,
    MissingApiKey,
    MissingDependencies,
    Authentication,
    RateLimit,
    ProviderRejected,
    ProviderUnavailable,
    Timeout,
    Connection,
    NoAdvice,
    RuntimeError,
    MissingRuntime,
    InvalidReply,
}

impl Failure {
    fn message(&self, provider: ExternalAdvisorProvider) -> String {
        match self {
            Self::MissingApiKey => format!(
                "Set {} in the Codex process environment.",
                provider.api_key_env()
            ),
            Self::MissingRuntime | Self::MissingDependencies => {
                "Install the Python runtime and SDKs at $CODEX_HOME/advisor-runtime.".to_string()
            }
            Self::Authentication => "The provider rejected the API credentials.".to_string(),
            Self::RateLimit => "The provider rate limit was reached.".to_string(),
            Self::ProviderRejected => {
                "The provider rejected the request. Check the model ID and API access.".to_string()
            }
            Self::Timeout => "The consultation timed out after at most 45 seconds.".to_string(),
            Self::ProviderUnavailable | Self::Connection => {
                "The provider could not complete the request.".to_string()
            }
            Self::NoAdvice => "The provider returned no usable advice.".to_string(),
            Self::InvalidRequest | Self::RuntimeError | Self::InvalidReply => {
                "The Python advisor runtime failed.".to_string()
            }
        }
    }
}

#[derive(Deserialize)]
struct Usage {
    input_tokens: Option<u64>,
    output_tokens: Option<u64>,
    cached_input_tokens: Option<u64>,
    cache_creation_input_tokens: Option<u64>,
    reasoning_tokens: Option<u64>,
}

#[derive(Deserialize)]
#[serde(tag = "status", rename_all = "snake_case")]
enum Reply {
    Ok {
        advice: String,
        usage: Usage,
    },
    Error {
        error: Failure,
        usage: Option<Usage>,
    },
}

pub(crate) async fn consult(
    codex_home: &Path,
    provider: ExternalAdvisorProvider,
    model: &str,
    brief: &str,
) -> Result<String, String> {
    let started = Instant::now();
    let reply =
        match tokio::time::timeout(TIMEOUT, run_worker(codex_home, provider, model, brief)).await {
            Ok(Ok(reply)) => reply,
            Ok(Err(error)) => Reply::Error { error, usage: None },
            Err(_) => Reply::Error {
                error: Failure::Timeout,
                usage: None,
            },
        };
    let (usage, error) = match &reply {
        Reply::Ok { usage, .. } => (Some(usage), None),
        Reply::Error { error, usage } => (usage.as_ref(), Some(error)),
    };
    tracing::info!(
        provider = provider.as_str(),
        model,
        latency_ms = started.elapsed().as_millis(),
        input_tokens = usage.and_then(|usage| usage.input_tokens),
        output_tokens = usage.and_then(|usage| usage.output_tokens),
        cached_input_tokens = usage.and_then(|usage| usage.cached_input_tokens),
        cache_creation_input_tokens = usage.and_then(|usage| usage.cache_creation_input_tokens),
        reasoning_tokens = usage.and_then(|usage| usage.reasoning_tokens),
        error = ?error,
        "External advisor consultation finished"
    );
    match reply {
        Reply::Ok { advice, .. } => Ok(advice),
        Reply::Error { error, .. } => Err(error.message(provider)),
    }
}

async fn run_worker(
    codex_home: &Path,
    provider: ExternalAdvisorProvider,
    model: &str,
    brief: &str,
) -> Result<Reply, Failure> {
    let key_env = provider.api_key_env();
    let key = std::env::var_os(key_env)
        .filter(|key| !key.is_empty())
        .ok_or(Failure::MissingApiKey)?;
    let python_path = if cfg!(windows) {
        "Scripts/python.exe"
    } else {
        "bin/python"
    };
    let python = codex_home.join("advisor-runtime").join(python_path);
    let mut command = Command::new(python);
    command
        .args(["-I", "-c", WORKER])
        .current_dir(codex_home)
        .env_clear()
        .env(key_env, key)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .kill_on_drop(/*kill_on_drop*/ true);
    #[cfg(windows)]
    if let Some(system_root) = std::env::var_os("SYSTEMROOT") {
        command.env("SYSTEMROOT", system_root);
    }
    let mut child = command.spawn().map_err(|err| match err.kind() {
        std::io::ErrorKind::NotFound => Failure::MissingRuntime,
        _ => Failure::RuntimeError,
    })?;
    let mut stdin = child.stdin.take().ok_or(Failure::RuntimeError)?;
    let request = json!({ "provider": provider.as_str(), "model": model, "brief": brief });
    stdin
        .write_all(request.to_string().as_bytes())
        .await
        .map_err(|_| Failure::RuntimeError)?;
    drop(stdin);

    let stdout = child.stdout.take().ok_or(Failure::RuntimeError)?;
    let mut response = Vec::new();
    let bytes = stdout
        .take(MAX_REPLY_BYTES + 1)
        .read_to_end(&mut response)
        .await
        .map_err(|_| Failure::RuntimeError)?;
    if bytes as u64 > MAX_REPLY_BYTES {
        return Err(Failure::InvalidReply);
    }
    let status = child.wait().await.map_err(|_| Failure::RuntimeError)?;
    if !status.success() {
        return Err(Failure::RuntimeError);
    }
    serde_json::from_slice(&response).map_err(|_| Failure::InvalidReply)
}
