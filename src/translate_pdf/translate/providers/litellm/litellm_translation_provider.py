import hashlib
import json
from typing import cast

from litellm import ModelResponse, completion

from ...model.translation_provider_config import TranslationProviderConfig
from ...model.translation_response_error import TranslationResponseError
from ...utils.response import build_translation_response_format, parse_translations
from ..translation_provider import TranslationProvider


class LiteLLMTranslationProvider(TranslationProvider):
    def __init__(self, config: TranslationProviderConfig) -> None:
        self._config = config
        identity = json.dumps(
            {
                "provider": self.name,
                "model": config.model,
                "api_base": config.resolved_api_base,
                "context_window_tokens": config.context_window_tokens,
                "max_output_tokens": config.max_output_tokens,
                "temperature": 0,
                "response_format_version": 1,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        self._cache_identity = hashlib.sha256(identity.encode("utf-8")).digest()

    @property
    def name(self) -> str:
        return "litellm"

    @property
    def model(self) -> str:
        return self._config.model

    @property
    def context_window_tokens(self) -> int:
        return self._config.context_window_tokens

    @property
    def max_output_tokens(self) -> int:
        return self._config.max_output_tokens

    @property
    def cache_identity(self) -> bytes:
        return self._cache_identity

    def translate_batch(
        self,
        page_number: int,
        spans: dict[int, str],
        prompt: str,
    ) -> dict[int, str]:
        provider_options = (
            {"num_ctx": self.context_window_tokens}
            if self.model.startswith(("ollama/", "ollama_chat/"))
            else {}
        )
        response = cast(
            ModelResponse,
            completion(
                model=self.model,
                api_base=self._config.resolved_api_base,
                messages=[
                    {"role": "system", "content": prompt},
                    {
                        "role": "user",
                        "content": json.dumps(
                            {"page": page_number, "spans": spans},
                            ensure_ascii=False,
                        ),
                    },
                ],
                temperature=0,
                stream=False,
                response_format=build_translation_response_format(set(spans)),
                max_tokens=self.max_output_tokens,
                num_retries=0,
                **provider_options,
            ),
        )
        if not response.choices:
            raise TranslationResponseError("empty model response")

        choice = response.choices[0]
        if choice.finish_reason in {"length", "max_tokens"}:
            raise TranslationResponseError(
                "response truncated at the output token limit"
            )
        content = choice.message.content
        if not isinstance(content, str):
            raise TranslationResponseError("empty model response")

        try:
            return parse_translations(content, set(spans))
        except (TypeError, ValueError) as error:
            raise TranslationResponseError(
                "invalid or incomplete translation JSON"
            ) from error
