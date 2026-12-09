"""Word-based retrieval steps work for text outside the Latin alphabet, and for accented words."""

from __future__ import annotations

from app.rag.text import content_terms, estimate_tokens, sentences, words


def test_accented_words_stay_whole_and_match_their_plain_spelling() -> None:
    assert words("Müller in Zürich") == ["muller", "in", "zurich"]  # was m/ller and "rich"
    assert content_terms("Straße") == content_terms("strasse")
    assert words("the plant’s output wasn't low") == ["the", "plant", "output", "wasn't", "low"]


def test_cyrillic_and_cjk_text_produce_terms() -> None:
    assert content_terms("Станция экспорт") == [
        "станция", "экспорт"]
    # Chinese has no spaces between words: overlapping character pairs are the search unit.
    assert words("合同条款") == ["合同", "同条", "条款"]


def test_cjk_token_estimate_counts_characters() -> None:
    assert estimate_tokens("合" * 1640) >= 1640  # was 2: one "word" for the whole run
    assert estimate_tokens("The plant exported 96,400 MWh in 2024.") == 12  # English unchanged


def test_sentence_boundaries_in_other_scripts_and_closing_quotes() -> None:
    assert sentences("Это первое. Второе.") == [
        "Это первое.", "Второе."]
    assert sentences("第一句。第二句！") == ["第一句。", "第二句！"]
    # The closing quote belongs to its sentence (it used to fall between two sentences and be lost).
    assert sentences('He said "stop." Then he left.') == ['He said "stop."', "Then he left."]
