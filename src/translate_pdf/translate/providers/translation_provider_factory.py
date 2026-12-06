from ..model.translation_provider_config import TranslationProviderConfig
from ..model.translation_provider_type import TranslationProviderType
from .litellm.litellm_translation_provider import LiteLLMTranslationProvider
from .translation_provider import TranslationProvider


class TranslationProviderFactory:
    @staticmethod
    def create(
        provider_type: TranslationProviderType | str,
        config: TranslationProviderConfig | None = None,
    ) -> TranslationProvider:
        provider_config = (
            TranslationProviderConfig() if config is None else config
        )
        match provider_type:
            case TranslationProviderType.LITELLM:
                return LiteLLMTranslationProvider(provider_config)
            case _:
                raise ValueError("Unsupported translation provider type")
