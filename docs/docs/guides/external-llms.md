---
id: external-llms
title: Using external LLMs
sidebar_position: 2
---

# Using external LLMs

OCR, translation, and visual lettering can use different models. The app uses LiteLLM model names: specify a provider prefix such as `openai/` or `anthropic/` followed by that provider's model ID. Check the provider's current model list and account requirements before choosing a model.

## Keep API keys in `.env`

Add the key to `.env` beside `app-config.yml`:

```dotenv
OPENAI_API_KEY=your-key
ANTHROPIC_API_KEY=your-key
```

Reference the variable in YAML instead of putting the secret in the config:

```yaml
translation:
  provider: litellm
  model: openai/gpt-4.1
  API_KEY_LLM: ${OPENAI_API_KEY}
  source_language: jpn
  target_language: eng
```

`.env` is ignored by Git. Do not commit API keys. Shell environment variables take precedence over values loaded from `.env`.

## Configure each step

Set the model and key in the step that should use it:

```yaml
ocr:
  provider: llm_ocr
  llm_ocr:
    model: openai/gpt-4.1
    API_KEY_LLM: ${OPENAI_API_KEY}

translation:
  provider: litellm
  model: anthropic/claude-sonnet-5-5
  API_KEY_LLM: ${ANTHROPIC_API_KEY}

text2pdf:
  llm:
    model: openai/gpt-4.1
    API_KEY_LLM: ${OPENAI_API_KEY}
```

The `text2pdf.llm` setting is used for visual layout and font decisions. A vision-capable model is required when `document_type` is `comic`, `manga`, or `manhwa`, and when `ocr.provider` is `llm_ocr`. Ordinary text translation only needs a model that supports text input.

The top-level `API_KEY_LLM` setting can provide a shared key. A step-level `API_KEY_LLM` overrides it, which is useful when steps use different providers. If the key is `null` or omitted, LiteLLM can use the provider's standard environment variable.

## Custom endpoints and limits

Use `api_base` when your provider uses a compatible custom endpoint, gateway, or self-hosted service. Ollama defaults to `http://localhost:11434`; DeepSeek defaults to `https://api.deepseek.com`.

```yaml
translation:
  model: openai/my-compatible-model
  API_KEY_LLM: ${OPENAI_API_KEY}
  api_base: https://llm-gateway.example.net/v1
  context_window_tokens: 32000
  max_output_tokens: 4096
```

`context_window_tokens` and `max_output_tokens` are optional provider limits. Leave them `null` to use the provider defaults. If you set both, the context window must be larger than the output limit so input text has room. Use a vision-capable model for any step that receives page images.
