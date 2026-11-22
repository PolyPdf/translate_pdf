import re
import unicodedata
from collections.abc import Sequence
from dataclasses import fields

from ..model.word_score import WordScore


def tokenize(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    # Keep accents, negation and numerical values. CJK uses character units.
    normalized = re.sub(r"([\u3040-\u30ff\u3400-\u9fff])", r" \1 ", normalized)
    return re.findall(r"[^\W_]+(?:[.,][0-9]+)*", normalized)


def synonym_map(groups: tuple[tuple[str, ...], ...]) -> dict[str, int]:
    result: dict[str, int] = {}
    for index, group in enumerate(groups):
        if len(group) < 2:
            raise ValueError("Synonym groups need at least two single words")
        for word in group:
            tokens = tokenize(word)
            if len(tokens) != 1 or tokens[0] in result:
                raise ValueError("Synonyms must be unique single words")
            result[tokens[0]] = index
    return result


def score_words(
    references: Sequence[str], candidate: str, synonyms: dict[str, int] | None = None
) -> WordScore:
    if not references:
        references = ("",)
    scores = [
        _align(tokenize(text), tokenize(candidate), synonyms or {})
        for text in references
    ]
    return max(scores, key=lambda score: (score.score, score.exact_words))


def _align(
    expected: list[str], actual: list[str], synonyms: dict[str, int]
) -> WordScore:
    # Rolling edit-distance rows retain operation counts without a quadratic matrix.
    # Entries: errors, exact, synonyms, substitutions, omissions, additions.
    previous = [(index, 0, 0, 0, 0, index) for index in range(len(actual) + 1)]
    for index, reference in enumerate(expected, 1):
        current = [(index, 0, 0, 0, index, 0)]
        for column, output in enumerate(actual, 1):
            exact = reference == output
            equivalent = (
                not exact
                and reference in synonyms
                and output in synonyms
                and synonyms[reference] == synonyms[output]
            )
            diagonal = previous[column - 1]
            substitution = (
                diagonal[0] + int(not exact and not equivalent),
                diagonal[1] + int(exact),
                diagonal[2] + int(equivalent),
                diagonal[3] + int(not exact and not equivalent),
                diagonal[4],
                diagonal[5],
            )
            above, left = previous[column], current[column - 1]
            omission = (
                above[0] + 1,
                above[1],
                above[2],
                above[3],
                above[4] + 1,
                above[5],
            )
            addition = (left[0] + 1, left[1], left[2], left[3], left[4], left[5] + 1)
            current.append(
                min(
                    (substitution, omission, addition),
                    key=lambda item: (item[0], -item[1], -item[2]),
                )
            )
        previous = current
    _, exact_count, synonym_count, substitutions, omissions, additions = previous[-1]
    return WordScore(
        len(expected),
        len(actual),
        exact_count,
        synonym_count,
        substitutions,
        omissions,
        additions,
    )


def combine_scores(scores: Sequence[WordScore]) -> WordScore:
    return WordScore(
        **{
            field.name: sum(getattr(score, field.name) for score in scores)
            for field in fields(WordScore)
        }
    )


def missing_terms(
    reference: str, candidate: str, required: tuple[str, ...]
) -> tuple[str, ...]:
    def count(tokens: list[str], term: list[str]) -> int:
        return sum(
            tokens[index : index + len(term)] == term for index in range(len(tokens))
        )

    expected, actual = tokenize(reference), tokenize(candidate)
    return tuple(
        term
        for term in required
        if count(actual, tokenize(term)) < count(expected, tokenize(term))
    )
