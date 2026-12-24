# Colvia modification: imports relocated to the embedded package namespace.
"""Read replacement labels from one pair of reviewed copies, entirely in memory."""
import re

from .engine.copy_names import KINDS

# Match the whole identifier, including a numbered variant. Keep Korean
# particles and English possessives in the original text outside the annotation.
kind = '|'.join(map(re.escape, KINDS))
LABEL = re.compile(
    rf"(?<![\w-])(?:{kind}) [A-Z]+(?:-[0-9]+)?(?=[가-힣]|(?![\w-]))"
)


def answer_register(copies, registered, selected, originals):
    used = {match.group() for copy in copies for match in LABEL.finditer(copy)}
    result = {}
    for name in registered:
        if name.replacement in used:
            result[name.replacement] = name.original
    for label, spellings in selected.items():
        if label not in used:
            continue
        # These groups reach the saved pair only after the user confirms
        # that the spellings sharing a label refer to the same identity.
        if label in result:
            result[label] = None
        else:
            result[label] = " / ".join(spellings.values()) or None
    # A label that was also present as literal source text has two possible
    # origins. Avoid revealing a real name for that ambiguous reference.
    for source in originals:
        for match in LABEL.finditer(source):
            if match.group() in result:
                result[match.group()] = None
    return result


MASK_OR_LABEL = re.compile(r"〔(?:업체|사람) 가림〕|\[(?:Vendor|Person) removed\]|" + LABEL.pattern)


def annotate(answer, register, unknown):
    return MASK_OR_LABEL.sub(lambda m: f"{m.group()} ({register.get(m.group()) or unknown})", answer)
