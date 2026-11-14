DEFAULT_OLLAMA_API_BASE = "http://localhost:11434"
DEFAULT_DEEPSEEK_API_BASE = "https://api.deepseek.com"
API_KEY_ENVIRONMENT_PATTERN = r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}"
LLM_CONFIG_KEYS = frozenset(
    {"model", "api_base", "API_KEY_LLM", "context_window_tokens", "max_output_tokens"}
)
