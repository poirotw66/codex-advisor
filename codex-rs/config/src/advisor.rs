#[derive(Clone, Copy)]
pub enum ExternalAdvisorProvider {
    Gemini,
    Claude,
}

impl ExternalAdvisorProvider {
    #[must_use]
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Gemini => "gemini",
            Self::Claude => "claude",
        }
    }

    #[must_use]
    pub fn api_key_env(self) -> &'static str {
        match self {
            Self::Gemini => "GEMINI_API_KEY",
            Self::Claude => "ANTHROPIC_API_KEY",
        }
    }
}

pub enum AdvisorModel<'a> {
    Off,
    Native(&'a str),
    External(ExternalAdvisorProvider, &'a str),
}

impl<'a> AdvisorModel<'a> {
    /// Returns `None` for a malformed external model selector.
    #[must_use]
    pub fn parse(selection: &'a str) -> Option<Self> {
        let (provider, model) = if let Some(model) = selection.strip_prefix("gemini:") {
            (ExternalAdvisorProvider::Gemini, model)
        } else if let Some(model) = selection.strip_prefix("claude:") {
            (ExternalAdvisorProvider::Claude, model)
        } else if selection == "off" {
            return Some(Self::Off);
        } else {
            return Some(Self::Native(selection));
        };

        (model.len() <= 128
            && model.starts_with(|c: char| c.is_ascii_alphanumeric())
            && model
                .bytes()
                .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.')))
        .then_some(Self::External(provider, model))
    }
}
