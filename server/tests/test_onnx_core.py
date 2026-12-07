"""The ONNX engine's pure parts: phonemes -> tokens, and splitting long text."""

import pytest

pytest.importorskip("numpy")
from kokoro_reader.engines.onnx import MAX_TOKENS, VOCAB, split_phonemes, tokenize  # noqa: E402


def test_vocab_has_misaki_symbols():
    assert len(VOCAB) == 114 and all(c in VOCAB for c in "AIOWYQ.,!? ")


def test_tokenize_drops_unknown_symbols():
    assert tokenize("hə") == [VOCAB["h"], VOCAB["ə"]]
    assert tokenize("h☃ə") == tokenize("hə")


def test_one_piece_per_sentence():
    assert split_phonemes("hˈɛlO.  wˈɜɹld!   ðˈɛɹ?") == ["hˈɛlO.", "wˈɜɹld!", "ðˈɛɹ?"]


def test_long_sentence_is_cut_at_commas_then_spaces():
    clause = "ə " * 100 + ","
    pieces = split_phonemes(clause * 6)
    assert len(pieces) > 1 and all(len(tokenize(p)) <= MAX_TOKENS for p in pieces)
    assert all(p.endswith(",") for p in pieces[:-1])
    no_commas = split_phonemes("ab " * 400)
    assert all(len(tokenize(p)) <= MAX_TOKENS for p in no_commas)
    assert "".join(no_commas).replace(" ", "") == ("ab" * 400)


def test_empty_text_gives_no_pieces():
    assert split_phonemes("  ") == []
