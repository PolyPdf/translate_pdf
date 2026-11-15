import hashlib
import json

from ....shared.litellm.utils.completion import complete
from ...model.translation_provider_config import TranslationProviderConfig
from ...model.translation_response_error import TranslationResponseError
from ...utils.response import (
    build_translation_response_format,
    parse_translations,
    serialize_translation_request,
)
from ..translation_provider import TranslationProvider


class LiteLLMTranslationProvider(TranslationProvider):
    def __init__(self, config: TranslationProviderConfig) -> None:
        self._config = config
        identity = json.dumps(
            {
                "provider": self.name,
                **config.public_settings,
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
    def context_window_tokens(self) -> int | None:
        return self._config.context_window_tokens

    @property
    def max_output_tokens(self) -> int | None:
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
        response = complete(
            self._config,
            [
                {"role": "system", "content": prompt},
                {
                    "role": "user",
                    "content": serialize_translation_request(page_number, spans),
                },
            ],
            response_format=build_translation_response_format(set(spans)),
        )
        if not response.choices:
            raise TranslationResponseError("empty model response")

        choice = response.choices[0]
        if choice.finish_reason == "content_filter":
            raise TranslationResponseError(
                "model filtered the translation response", retryable=False
            )
        if choice.finish_reason in {"length", "max_tokens"}:
            raise TranslationResponseError(
                "response truncated at the output token limit"
            )
        content = choice.message.content
        if not isinstance(content, str):
            raise TranslationResponseError("empty model response")

        try:
            return parse_translations(content, set(spans))
        except TranslationResponseError:
            raise
        except (TypeError, ValueError) as error:
            raise TranslationResponseError(
                "invalid or incomplete translation JSON"
            ) from error
