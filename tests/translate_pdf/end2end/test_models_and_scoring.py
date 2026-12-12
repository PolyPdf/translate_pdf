import pytest

from translate_pdf.end2end.model.end2end_config import End2EndConfig
from translate_pdf.end2end.model.word_score import WordScore
from translate_pdf.end2end.utils.scoring import (
    combine_scores,
    missing_terms,
    score_words,
    synonym_map,
    tokenize,
)
from translate_pdf.shared.config.model.constant import PROJECT_ROOT
from translate_pdf.shared.config.model.end2end_config import (
    _validate_final_language,
    _validate_repetitions,
)
from translate_pdf.shared.language.model.language import Language


def test_end2end_config_defaults_and_valid_overrides() -> None:
    defaults = End2EndConfig()
    assert defaults.final_language == "spa"
    assert defaults.repetitions == 3
    assert defaults.minimum_score == 90
    assert defaults.manifest.is_absolute()
    assert defaults.results_directory == PROJECT_ROOT / "data" / "end2end"
    configured = End2EndConfig(final_language=Language.FRENCH, file="a.pdf")
    assert configured.final_language is Language.FRENCH


@pytest.mark.parametrize("language", ["", "spa", "Spanish"])
def test_end2end_config_rejects_invalid_final_language(language: str) -> None:
    with pytest.raises(TypeError, match="final_language"):
        End2EndConfig(final_language=language)


def test_end2end_config_rejects_non_string_final_language() -> None:
    with pytest.raises(TypeError, match="final_language"):
        _validate_final_language(None)


@pytest.mark.parametrize("repetitions", [True, 0, -1])
def test_end2end_config_rejects_invalid_repetitions(repetitions: int) -> None:
    with pytest.raises(ValueError, match="repetitions"):
        End2EndConfig(repetitions=repetitions)


def test_end2end_config_rejects_non_integer_repetitions() -> None:
    with pytest.raises(ValueError, match="repetitions"):
        _validate_repetitions(1.5)


@pytest.mark.parametrize("field", ["minimum_score", "maximum_drop"])
@pytest.mark.parametrize("value", [True, -1, 101, float("nan")])
def test_end2end_config_rejects_invalid_score_limits(field: str, value: object) -> None:
    with pytest.raises(ValueError, match=field):
        End2EndConfig(**{field: value})


def test_end2end_config_rejects_conflicting_selection() -> None:
    with pytest.raises(ValueError, match="Choose"):
        End2EndConfig(file="a.pdf", cases=("a",))


@pytest.mark.parametrize("baseline_suite_id", [0, True])
def test_end2end_config_rejects_invalid_baseline_suite_id(
    baseline_suite_id: int | bool,
) -> None:
    with pytest.raises(ValueError, match="baseline_suite_id"):
        End2EndConfig(baseline_suite_id=baseline_suite_id)


def test_word_score_empty_reference_and_errors() -> None:
    assert WordScore().score == 100
    assert WordScore(output_words=1).score == 0
    assert WordScore(reference_words=2, substitutions=1, omissions=1).score == 0


def test_tokenize_normalizes_unicode_accents_cjk_and_numbers() -> None:
    assert tokenize("Ｃafé, 12.5 日本語。") == ["café", "12.5", "日", "本", "語"]


def test_synonyms_are_validated_and_scored() -> None:
    synonyms = synonym_map((("quick", "fast"),))
    score = score_words(("the quick fox",), "the fast fox", synonyms)
    assert score.score == 100
    assert score.synonym_words == 1


@pytest.mark.parametrize(
    ("groups", "message"),
    [
        ((("only",),), "at least two"),
        ((("two words", "another"),), "unique single words"),
        ((("fast", "quick"), ("fast", "rapid")), "unique single words"),
    ],
)
def test_synonym_map_rejects_invalid_groups(
    groups: tuple[tuple[str, ...], ...], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        synonym_map(groups)


def test_word_scoring_covers_exact_substitution_omission_and_addition() -> None:
    assert score_words(("one two",), "one two").exact_words == 2
    substitution = score_words(("one two",), "one red")
    assert substitution.substitutions == 1
    assert substitution.score == 50
    omission = score_words(("one two",), "one")
    assert omission.omissions == 1
    addition = score_words(("one",), "one extra")
    assert addition.additions == 1
    assert score_words((), "").score == 100


def test_best_reference_and_missing_required_terms() -> None:
    best = score_words(("Hola mundo", "Buenas tardes"), "Buenas tardes")
    assert best.score == 100
    assert missing_terms("Ana said no no", "Ana said no", ("Ana", "no")) == ("no",)
    assert missing_terms("plain text", "plain text", ()) == ()


def test_combine_scores_sums_every_counter() -> None:
    first = score_words(("one two",), "one")
    second = score_words(("three",), "three extra")
    combined = combine_scores((first, second))
    assert combined.reference_words == 3
    assert combined.output_words == 3
    assert combined.exact_words == 2
    assert combined.omissions == 1
    assert combined.additions == 1
