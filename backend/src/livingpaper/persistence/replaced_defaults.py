"""The earlier versions of a default prompt, kept as hashes. A prompt in data/prompts.json that is still exactly one of them was never
edited by the user, so an update can replace it with the new default without losing anything: everybody gets the improvement. An
edited prompt is never touched.

Add the hash of the previous default here (SHA-256 of the template, line endings as LF, in lowercase hex) each time a default prompt
changes. The hashes of the .NET version are kept, so a prompt from any earlier version is still recognized."""

import hashlib
import re
from collections.abc import Mapping

HASHES: dict[str, frozenset[str]] = {
    "analysis.readPart": frozenset(
        {
            "d029eddb1b4d67b59bef66a02788f44458f92778bde9b7ea963a9a8a2f66e160",
            "4950cab43b03936dcc74bee6ef6c3f0e95071953eeb4e8d23a81dd4c27ea28b5",
            "1de6c3510b62878e125d9a5d71d716d2de7aeea18f490ad4b7a6108928991fb5",
            "48e1da9e13bf9abfa7efb86626ed5a6af24db22f21b21531832d22044e39d3e2",
            "299a15c8cf1424fe5fb879488329a5ad165145461f70da0ba81b06c906035676",
        }
    ),
    "chat.system": frozenset(
        {
            "ad28d64e01a6818fcfddec26d7c12d60478dc9747903ee337383627b9c44b3f8",
            "dc2d351574b4c255bf44fef9233392bf51a426cd3d9a82c95ab0d24e354b0bb3",
            "534ce5991fb332d7d02d7a0d76576cae8180265690a9117d7098057dcb3df7ad",
            "bbb02899fbd15b9f82a7628b5c134af3e92bce6bf10d9cffe72282d4027c39d1",
            "efb59958489d3f077701774cd7ba6d1f814a8b3ad289bdc476262f5b342a2037",
        }
    ),
}

# The line endings .NET's ReplaceLineEndings knows: CR LF, CR, LF, NEL, LS, PS and FF.
_LINE_ENDINGS = re.compile("\r\n|[\r\n\u0085  \u000c]")


def normalize_line_endings(text: str) -> str:
    return _LINE_ENDINGS.sub("\n", text)


def was_shipped(key: str, template: str, hashes: Mapping[str, frozenset[str]] | None = None) -> bool:
    known = (HASHES if hashes is None else hashes).get(key)
    if not known:
        return False
    return hashlib.sha256(normalize_line_endings(template).encode("utf-8")).hexdigest() in known
