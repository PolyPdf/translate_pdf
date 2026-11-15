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
  llm:
    model: openai/gpt-6-luna
    API_KEY_LLM: ${OPENAI_API_KEY}
  source_language: jpn
  target_language: eng
```

`.env` is ignored by Git. Do not commit API keys. Shell environment variables take precedence over values loaded from `.env`.

## Set a global model and key

Use `global.llm` to apply shared LLM settings to every step:

```yaml
global:
  llm:
    model: openai/gpt-6-luna
    API_KEY_LLM: ${OPENAI_API_KEY}
```

Each field present in `global.llm` overrides that field in OCR, translation, and lettering configuration. Other local fields such as `api_base` and token limits continue to apply when they are not set globally. Global `model` and `API_KEY_LLM` values therefore take precedence over per-step values.

## Configure each step

Use an `llm` block for each step's local settings. Step values apply when the corresponding field is not set globally:

```yaml
ocr:
  provider: llm_ocr
  llm:
    model: openai/gpt-6-luna
    API_KEY_LLM: ${OPENAI_API_KEY}

translation:
  provider: litellm
  llm:
    model: anthropic/claude-sonnet-5-5
    API_KEY_LLM: ${ANTHROPIC_API_KEY}

text2pdf:
  llm:
    model: openai/gpt-6-luna
    API_KEY_LLM: ${OPENAI_API_KEY}
```

The `text2pdf.llm` setting is used for visual layout and font decisions. Visual lettering is always enabled and requires a vision-capable model. LLM OCR also requires image input when `ocr.provider` is `llm_ocr`. Ordinary text translation only needs a model that supports text input.

`global.llm.API_KEY_LLM` has priority over every step-level key, including an explicitly configured local key. If no global or local key is configured, LiteLLM can use the provider's standard environment variable. See [LiteLLM's provider list](https://docs.litellm.ai/docs/providers) for the model names and provider settings supported by LiteLLM.

## Custom endpoints and limits

Use `api_base` when your provider uses a compatible custom endpoint, gateway, or self-hosted service. Ollama defaults to `http://localhost:11434`; DeepSeek defaults to `https://api.deepseek.com`.

```yaml
translation:
  llm:
    model: openai/my-compatible-model
    API_KEY_LLM: ${OPENAI_API_KEY}
    api_base: https://llm-gateway.example.net/v1
    context_window_tokens: 32000
    max_output_tokens: 4096
```

`context_window_tokens` and `max_output_tokens` are optional provider limits. Leave them `null` to use the provider defaults. If you set both, the context window must be larger than the output limit so input text has room. Use a vision-capable model for any step that receives page images.
