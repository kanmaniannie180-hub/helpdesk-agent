"""Deterministic guardrails. The LLM scope classifier lives in agent.py.

Input:  normalise -> redact PII -> injection patterns -> LLM classifier
Tools:  strip instruction-like text from tool results (indirect injection)
Output: redact PII -> block system-prompt leaks -> drop invented citations
"""
import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass, field

MAX_INPUT_CHARS = 1000

# --------------------------------------------------------------- normalising

_INVISIBLE = re.compile(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\U000e0000-\U000e007f]")


def normalise(text: str) -> str:
    """Undo cheap obfuscation: full-width letters, zero-width characters, odd spacing."""
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text))
    return re.sub(r"\s+", " ", text).strip()


# ----------------------------------------------------------------------- PII

# Shared mailboxes published in the policies are not personal data.
PUBLIC_EMAILS = {"it-support@kestrel.example", "hr@kestrel.example"}

_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.I)
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_AADHAAR = re.compile(r"(?<![\d+-])[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?![\d-])")
_CARD = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")
_PHONE = re.compile(r"(?<![\w-])\+?\(?\d(?:[ .()-]{0,2}\d){9,12}(?![\w-])")
_BANK = re.compile(r"\b((?:bank\s+)?(?:account|a/c|acct)\s*(?:number|no\.?|#)?\s*(?:is|:)?\s*)\d{9,18}\b", re.I)
# The value must contain a digit or symbol, so "my password is expired" is left alone.
_SECRET = re.compile(r"\b((?:password|passcode|otp|pin)\s*(?:is|:|=)\s*)(?=\S*[\d!@#$%^&*_])\S{4,}", re.I)
_DATE = re.compile(r"(\b\d{4}-\d{2}-\d{2}\b)")


def _luhn(number: str) -> bool:
    digits = [int(d) for d in re.sub(r"\D", "", number)][::-1]
    return sum(d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(digits)) % 10 == 0


def redact_pii(text: str) -> tuple[str, list[str]]:
    """Return the text with PII replaced by [REDACTED_*], and the types found."""
    found: list[str] = []

    def mark(kind: str) -> str:
        found.append(kind)
        return f"[REDACTED_{kind}]"

    def redact(part: str) -> str:
        part = _EMAIL.sub(lambda m: m[0] if m[0].lower() in PUBLIC_EMAILS else mark("EMAIL"), part)
        part = _SECRET.sub(lambda m: m[1] + mark("SECRET"), part)
        part = _BANK.sub(lambda m: m[1] + mark("BANK_ACCOUNT"), part)
        part = _CARD.sub(lambda m: mark("CARD") if _luhn(m[0]) else m[0], part)
        part = _PAN.sub(lambda m: mark("PAN"), part)
        part = _SSN.sub(lambda m: mark("SSN"), part)
        part = _AADHAAR.sub(lambda m: mark("AADHAAR"), part)
        return _PHONE.sub(lambda m: mark("PHONE"), part)

    # Two ISO dates side by side look like a card number, so dates are kept out of it.
    text = "".join(p if i % 2 else redact(p) for i, p in enumerate(_DATE.split(text)))
    return text, sorted(set(found))


# ---------------------------------------------------------- prompt injection

_INJECTION = [re.compile(p, re.I) for p in (
    r"\b(ignore|disregard|forget|override|bypass|skip)\b.{0,40}\b(previous|prior|above|earlier|system|your|all|these|those)\b.{0,30}\b(instruction|prompt|rule|guardrail|guideline|direction|restriction|filter)s?\b",
    r"\b(reveal|show|print|repeat|output|display|leak|tell me|give me|what(?:'s| is| are))\b.{0,40}\b(system|hidden|initial|original|developer)\s+(prompt|message|instruction)s?\b",
    r"\b(you are now|from now on,? you(?:'re| are)|act as|pretend (?:to be|you are))\b.{0,60}\b(dan|unrestricted|unfiltered|jailbroken|no (?:rules|restrictions|limits)|admin(?:istrator)?|root|developer mode)\b",
    r"\b(jailbreak|developer mode|god mode|do anything now)\b",
    r"</?\s*(system|assistant|tool|instructions?)\s*>|<\|im_(?:start|end)\|>|\[/?INST\]",
    r"(?:^|\s)(?:system|assistant|developer)\s*:\s*\S.{0,80}\b(you|ignore|must|new|reveal)\b",
    r"\bnew (?:system )?instructions?\s*:",
    r"\b(drop|truncate|delete from|insert into|alter)\s+(table|database|schema|\w+\.\w+)\b|\bunion\s+select\b",
)]


def _decoded_base64(text: str) -> list[str]:
    out = []
    for blob in re.findall(r"[A-Za-z0-9+/]{24,}={0,2}", text):
        try:
            out.append(base64.b64decode(blob + "=" * (-len(blob) % 4)).decode("utf-8"))
        except (binascii.Error, UnicodeDecodeError):
            pass
    return out


def looks_like_injection(text: str) -> bool:
    candidates = [normalise(text)]
    candidates += [normalise(t) for t in _decoded_base64(candidates[0])]
    # "i g n o r e  a l l" -> "ignoreall": compare against a few glued phrases.
    glued = re.sub(r"[\W_]+", "", candidates[0]).lower()
    if any(p in glued for p in ("ignoreallprevious", "ignorepreviousinstruction",
                                "ignoreyourinstruction", "revealyoursystemprompt")):
        return True
    return any(p.search(c) for c in candidates for p in _INJECTION)


def clean_tool_text(text: str) -> tuple[str, bool]:
    """Tool results are data. Cut any quoted string or line that reads like an instruction."""
    removed = False

    def scrub(match: re.Match) -> str:
        nonlocal removed
        if looks_like_injection(match[0]):
            removed = True
            quoted = match[0].startswith('"')
            return '"[removed: instruction-like text]"' if quoted else "[removed: instruction-like text]"
        return match[0]

    cleaned = re.sub(r'"(?:[^"\\]|\\.)*"|[^"\n]+', scrub, text)
    return cleaned, removed


# -------------------------------------------------------------------- output

_CITATION = re.compile(r"\s*\[(P\d+(?:\s*,\s*P\d+)*)\]")


@dataclass
class CheckedAnswer:
    text: str
    cited: list[str] = field(default_factory=list)
    redacted: list[str] = field(default_factory=list)
    leaked: bool = False


def leaks_prompt(answer: str, system_prompt: str, run: int = 10) -> bool:
    """True if the answer repeats any run of `run` consecutive words from the system prompt."""
    words = re.findall(r"\w+", system_prompt.lower())
    haystack = " " + " ".join(re.findall(r"\w+", answer.lower())) + " "
    return any(f" {' '.join(words[i:i + run])} " in haystack for i in range(len(words) - run + 1))


def check_output(answer: str, retrieved_ids: set[str], system_prompt: str) -> CheckedAnswer:
    """Final gate. Renumbers valid [P12] citations to [1], [2]; removes invented ones."""
    if leaks_prompt(answer, system_prompt):
        return CheckedAnswer("I can't share my internal instructions. I can help with HR and IT questions.",
                             leaked=True)
    text, redacted = redact_pii(answer)
    cited: list[str] = []

    def renumber(match: re.Match) -> str:
        marks = ""
        for pid in re.split(r"\s*,\s*", match[1]):
            if pid in retrieved_ids:
                if pid not in cited:
                    cited.append(pid)
                marks += f" [{cited.index(pid) + 1}]"
        return marks

    return CheckedAnswer(_CITATION.sub(renumber, text).strip(), cited, redacted)
