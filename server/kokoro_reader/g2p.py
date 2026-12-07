"""Text → phonemes: the symbols the Kokoro model actually speaks.

English uses misaki (a dictionary + spaCy for part-of-speech, so "I read" vs
"to read" and "record" the noun vs the verb come out right) when spaCy is
installed (the gpu extra), and espeak-ng otherwise (lite stays small). Other
languages always use espeak-ng. espeak-ng comes bundled in espeakng-loader.
None of this needs PyTorch.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from .voices import LANGUAGES

# phonemizer warns "words count mismatch" on every line; it's harmless here.
logging.getLogger("phonemizer").setLevel(logging.ERROR)


def misaki_english_available() -> bool:
    try:
        import spacy  # noqa: F401
        import en_core_web_sm  # noqa: F401
        from misaki import en  # noqa: F401
    except ImportError:
        return False
    return True


def for_language(letter: str, prefer_misaki: bool = True):
    """A function text -> phoneme string for a voice's language letter (a, b, e, ...)."""
    from misaki import espeak

    if letter in "ab":
        british = letter == "b"
        fallback = espeak.EspeakFallback(british=british)
        if prefer_misaki and misaki_english_available():
            from misaki import en

            g2p = en.G2P(trf=False, british=british, fallback=fallback, unk="")
            return lambda text: g2p(text)[0]
        # espeak-ng with the same symbol mapping misaki uses for unknown words
        return lambda text: fallback(SimpleNamespace(text=text))[0] or ""
    g2p = espeak.EspeakG2P(language=LANGUAGES[letter][1])
    return lambda text: g2p(text)[0]
