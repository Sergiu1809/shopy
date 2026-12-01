"""Text to speech (GH-52; D-009, D-010, D-020, PATTERN-012).

Sentences, a normalizer to speakable Romanian, the Azure REST provider and the
metered call: the global cap before, one `tts` usage_ledger row after (units =
characters). Only guarded reply text reaches here; audio is never stored or logged.
"""

import os
import re
from collections.abc import Mapping
from typing import Protocol
from xml.sax.saxutils import escape

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.usage.ledger import (
    daily_cap_eur,
    estimate_cost_eur,
    record,
    spent_today_eur,
    unit_price_eur,
)

PRICE_VARIABLE = "PRICE_AZURE_TTS_EUR_PER_1M_CHARS"
DEFAULT_VOICE = "ro-RO-AlinaNeural"
AZURE_TIMEOUT_SECONDS = 15
OUTPUT_FORMAT = "audio-24khz-48kbitrate-mono-mp3"


class TtsProvider(Protocol):
    provider: str
    mime_type: str

    async def synthesize(self, text: str) -> bytes: ...


class AzureTtsProvider:
    provider = "azure"
    mime_type = "audio/mpeg"

    def __init__(self, key: str, region: str, voice: str) -> None:
        self._key = key
        self._url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
        self._voice = voice

    async def synthesize(self, text: str) -> bytes:
        ssml = (
            "<speak version='1.0' xml:lang='ro-RO'>"
            f"<voice name='{escape(self._voice)}'>{ssml_body(text)}</voice></speak>"
        )
        async with httpx.AsyncClient(timeout=AZURE_TIMEOUT_SECONDS) as client:
            response = await client.post(
                self._url,
                content=ssml.encode(),
                headers={
                    "Ocp-Apim-Subscription-Key": self._key,
                    "Content-Type": "application/ssml+xml",
                    "X-Microsoft-OutputFormat": OUTPUT_FORMAT,
                    "User-Agent": "shopy",
                },
            )
        if response.status_code != 200:
            raise RuntimeError(f"azure tts ({response.status_code})")
        return response.content


async def metered_synthesize(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    provider: TtsProvider,
    user_id: int,
    text: str,
    env: Mapping[str, str] = os.environ,
) -> bytes | None:
    """The audio, or None at the global cap (no call). `ConfigError` on a bad price."""
    price = unit_price_eur(env, PRICE_VARIABLE)
    cap = daily_cap_eur(env)
    async with sessionmaker() as session:
        if await spent_today_eur(session) >= cap:
            return None
    audio = await provider.synthesize(text)
    async with sessionmaker() as ledger, ledger.begin():
        await record(
            ledger,
            provider=provider.provider,
            operation="tts",
            units=len(text),
            estimated_cost_eur=estimate_cost_eur(len(text), price),
            user_id=user_id,
        )
    return audio


# --- sentences and the normalizer -----------------------------------------------------


# Address and common abbreviations, read in full (their dot is not a sentence end).
_ABBREVIATIONS = {
    "nr": "numărul", "str": "strada", "bl": "blocul", "sc": "scara",
    "ap": "apartamentul", "et": "etajul", "jud": "județul", "sect": "sectorul",
    "bd": "bulevardul", "bdul": "bulevardul", "b-dul": "bulevardul",
    "șos": "șoseaua", "sos": "șoseaua", "loc": "localitatea", "tel": "telefon",
    "buc": "bucăți", "aprox": "aproximativ", "ex": "de exemplu", "etc": "etcetera",
}  # fmt: skip
_ABBREVIATION = re.compile(
    r"(?<![\w-])("
    + "|".join(sorted(map(re.escape, _ABBREVIATIONS), key=len, reverse=True))
    + r")\.(?=\s|\d|$)|(?<![\w-])(nr)(?=\s+\d)",
    re.IGNORECASE,
)
# Clothing sizes spoken as Romanian letter names.
_SIZES = {
    "XXXL": "xxxel", "XXL": "xxel", "XL": "xel", "XS": "ics es",
}  # fmt: skip
_SIZE = re.compile(r"(?<![\w-])(XXXL|XXL|XL|XS)(?![\w-])")
# S, M, L start with "e" when spoken, which Romanian reads "ie": sent as IPA.
_LETTER_SIZES = {"S": "es", "M": "em", "L": "el"}
_LETTER_SIZE = re.compile(r"(?<![\w-])[SML](?![\w-])")


def _expand(text: str) -> str:
    text = _ABBREVIATION.sub(lambda m: _ABBREVIATIONS[(m[1] or m[2]).lower()], text)
    return _SIZE.sub(lambda m: _SIZES[m[1]], text)


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?…])\s+", _expand(text.strip())) if s]


def display_sentences(text: str) -> list[tuple[str, str]]:
    """(as shown, as spoken) per sentence, with the same boundaries as `sentences`:
    a piece ending in an abbreviation ("str.") joins the next one."""
    out: list[str] = []
    carry = ""
    for piece in re.split(r"(?<=[.!?…])\s+", text.strip()):
        carry = f"{carry} {piece}" if carry else piece
        if re.search(r"[.!?…]$", _expand(carry)):
            out.append(carry)
            carry = ""
    if carry:
        out.append(carry)
    return [(s, _expand(s)) for s in out if s]


_UNITS = [
    "zero", "unu", "doi", "trei", "patru", "cinci", "șase", "șapte", "opt", "nouă",
    "zece", "unsprezece", "doisprezece", "treisprezece", "paisprezece",
    "cincisprezece", "șaisprezece", "șaptesprezece", "optsprezece", "nouăsprezece",
]  # fmt: skip
_TENS = [
    "", "", "douăzeci", "treizeci", "patruzeci", "cincizeci", "șaizeci",
    "șaptezeci", "optzeci", "nouăzeci",
]  # fmt: skip


def _below_100(n: int) -> str:
    if n < 20:
        return _UNITS[n]
    tens, unit = divmod(n, 10)
    return _TENS[tens] + (f" și {_UNITS[unit]}" if unit else "")


def _below_1000(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = []
    if hundreds == 1:
        parts.append("o sută")
    elif hundreds == 2:
        parts.append("două sute")
    elif hundreds:
        parts.append(f"{_below_100(hundreds)} sute")
    if rest or not hundreds:
        parts.append(_below_100(rest))
    return " ".join(parts)


def _feminine(words: str) -> str:
    return re.sub(r"\bdoi$", "două", re.sub(r"\bunu$", "una", words))


def _needs_de(n: int) -> bool:
    return n >= 20 and (n % 100 == 0 or n % 100 >= 20)


def number(n: int) -> str:
    """Romanian words for 0 ≤ n < 1 000 000 000 (masculine)."""
    if n >= 1_000_000:
        return str(n)
    thousands, rest = divmod(n, 1000)
    parts = []
    if thousands == 1:
        parts.append("o mie")
    elif thousands:
        de = " de" if _needs_de(thousands) else ""
        parts.append(f"{_feminine(_below_1000(thousands))}{de} mii")
    if rest or not thousands:
        parts.append(_below_1000(rest))
    return " ".join(parts)


def _count(n: int, one: str, many: str) -> str:
    if n == 1:
        return f"un {one}"
    return f"{number(n)}{' de' if _needs_de(n) else ''} {many}"


_UNIT_WORDS = {
    "cm": "centimetri",
    "mm": "milimetri",
    "kg": "kilograme",
    "g": "grame",
    "ml": "mililitri",
    "l": "litri",
}


def _price(match: re.Match[str]) -> str:
    lei = int(match[1])
    bani = int((match[2] or "0").ljust(2, "0"))
    spoken = _count(lei, "leu", "lei")
    if bani:
        spoken += f" și {_count(bani, 'ban', 'bani')}"
    return spoken


def normalize(text: str) -> str:
    text = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", text)  # 1.299 → 1299
    text = re.sub(r"\b(\d+)(?:,(\d{1,2}))?\s*(?:lei|RON)\b", _price, text)
    text = re.sub(
        r"\b(\d+)\s*(cm|mm|kg|g|ml|l)\b",
        lambda m: _count(int(m[1]), _UNIT_WORDS[m[2]], _UNIT_WORDS[m[2]]),
        text,
    )
    text = re.sub(r"\b(\d+)\s*%", lambda m: f"{number(int(m[1]))} la sută", text)
    text = re.sub(
        r"\b(\d+),(\d+)\b",
        lambda m: f"{number(int(m[1]))} virgulă {number(int(m[2]))}",
        text,
    )
    return re.sub(r"\b\d+\b", lambda m: number(int(m[0])), text)


# English brand and product words, spelled for the Romanian voice (Alina has no
# <lang> support, so <sub alias> carries the pronunciation).
ENGLISH_WORDS = {
    "nike": "naichi", "air": "er",
    "adidas": "adidas", "puma": "piuma", "fleece": "flis",
    "hoodie": "hudi", "sneakers": "snichers", "apple": "epăl", "iphone": "aifon",
    "airpods": "erpods", "shoulders": "șoldărs", "fairy": "feri", "duck": "dac",
    "mr": "mister", "muscle": "masăl",
    "north": "nort", "armour": "armăr",
    "tommy": "tomi", "hilfiger": "hilfigăr", "calvin": "calvin", "klein": "clain",
    "levi's": "livais", "lee": "li", "wrangler": "rengler", "reserved": "rizărvd",
    "yankee": "ienchi", "candle": "chendăl", "russell": "rasel", "hobbs": "hobs",
    "maybelline": "meibelin", "york": "iorc",
    "gillette": "jilet", "colgate": "colgheit", "listerine": "listărin",
    "dove": "dav", "vanish": "veniș", "woolite": "vulait", "logitech": "lojitec",
    "cillit": "silit", "bang": "beng", "jeans": "jins", "t-shirt": "tișărt",
    "smartwatch": "smartuoci", "wireless": "uairles", "bluetooth": "blutut",
    "outdoor": "autdor", "running": "raning",
    "adicolor": "adicolăr",
    "ajax": "eigiax",
    "anker": "encăr",
    "anthelios": "antelios",
    "ariel": "eriăl",
    "babyliss": "bebilis",
    "bioderma": "bioderma",
    "bonux": "bonucs",
    "brabantia": "brabanția",
    "braun": "braun",
    "cerave": "sirăvi",
    "cif": "sif",
    "coccolino": "cocolino",
    "columbia": "columbia",
    "curver": "curvăr",
    "domestos": "domestos",
    "dormeo": "dormeo",
    "dri-fit": "drai fit",
    "dryvent": "drai vent",
    "effaclar": "efaclar",
    "elseve": "elsev",
    "eucerin": "oițerin",
    "fiskars": "fiscars",
    "frosch": "froș",
    "fructis": "fructis",
    "galaxy": "galacsi",
    "heatgear": "hit ghir",
    "hummel": "humel",
    "ikea": "icheia",
    "jbl": "jei bi el",
    "kappa": "capa",
    "l'or": "lor",
    "leifheit": "laifhait",
    "logi": "loji",
    "luminarc": "luminarc",
    "macbook": "mecbuc",
    "motionsense": "moșăn sens",
    "nokia": "nochia",
    "novamin": "novamin",
    "nuptse": "naptsi",
    "oneblade": "uan bleid",
    "oral-b": "oral bi",
    "palmolive": "palmoliv",
    "pantene": "pantin",
    "pegasus": "pegasus",
    "persil": "persil",
    "perwoll": "pervol",
    "philips": "filips",
    "powercore": "pauăr cor",
    "pyrex": "pairecs",
    "redmi": "redmi",
    "remington": "remingtăn",
    "revitalift": "revitalift",
    "rexona": "recsona",
    "roche-posay": "roș pozei",
    "rowenta": "roventa",
    "schwarzkopf": "șvarțcopf",
    "sensibio": "sensibio",
    "sensodyne": "sensodain",
    "sonicare": "sonicher",
    "sony": "soni",
    "spontex": "spontecs",
    "taft": "taft",
    "tefal": "tefal",
    "trefoil": "trifoil",
    "uvmune": "iu vi miun",
    "vichy": "vișí",
    "vileda": "vileda",
    "windrunner": "uind ranăr",
    "xiaomi": "șaomi",
    "zara": "zara",
    "zwilling": "țviling",
    "dercos": "dercos",
    "lamart": "lamart",
    "heinner": "hainăr",
    "sencor": "sencor",
    "gerovital": "gerovital",
    "action": "ecșăn",
    "active": "ectiv",
    "all": "ol",
    "allin": "ol in",
    "all-in-": "ol in",
    "ambition": "embișăn",
    "beanie": "bini",
    "beige": "beij",
    "black": "blec",
    "blueberries": "bluberiz",
    "body": "bodi",
    "bolt": "bolt",
    "booster": "bustăr",
    "brown": "braun",
    "buds": "bads",
    "bustier": "bustie",
    "cherry": "ceri",
    "chambray": "șambrei",
    "chino": "cino",
    "clean": "clin",
    "club": "clab",
    "collection": "colecșăn",
    "color": "calăr",
    "colors": "calărz",
    "comfort": "camfort",
    "composition": "compozișăn",
    "convertible": "convertibăl",
    "cool": "cul",
    "cotton": "cotăn",
    "creations": "crieișănz",
    "creme": "crem",
    "crew": "cru",
    "crystal": "cristal",
    "curl": "cărl",
    "daily": "deili",
    "deep": "dip",
    "delicates": "delicăts",
    "discs": "discs",
    "down": "daun",
    "drawerstore": "dror stor",
    "dry": "drai",
    "earbuds": "irbads",
    "essentials": "esențăls",
    "excellence": "ecselăns",
    "express": "ecspres",
    "filler": "filăr",
    "fit": "fit",
    "flip": "flip",
    "fresh": "freș",
    "functional": "fancșănăl",
    "glass": "glas",
    "gold": "gould",
    "gourmet": "gurmei",
    "grow": "grou",
    "hot": "hot",
    "hub": "hab",
    "ice": "ais",
    "infinity": "infiniti",
    "invisible": "invizibăl",
    "ivory": "aivori",
    "knit": "nit",
    "lash": "leș",
    "lemon": "lemăn",
    "lime": "laim",
    "lined": "laind",
    "matte": "mat",
    "men": "men",
    "moisture": "moiscior",
    "mountain": "mauntin",
    "mouse": "maus",
    "multi-device": "malti divais",
    "naturals": "neciurălz",
    "newicon": "niu aicăn",
    "nude": "niud",
    "orchid": "orchid",
    "originals": "orijinălz",
    "packable": "pecabăl",
    "performance": "părformăns",
    "pine": "pain",
    "plain": "plein",
    "poreless": "porles",
    "power": "pauăr",
    "powerbank": "pauăr benc",
    "proper": "propăr",
    "protect": "protect",
    "pure": "piur",
    "purple": "părpăl",
    "quantum": "cuantum",
    "rainbow": "reinbou",
    "regular": "reghiular",
    "renew": "riniu",
    "repair": "ripher",
    "resolve": "rizolv",
    "rider": "raidăr",
    "ridge": "rij",
    "rival": "raivăl",
    "salty": "solti",
    "scale": "scheil",
    "seal": "sil",
    "sensational": "sensheișănăl",
    "sensitive": "sensitiv",
    "series": "siriz",
    "shine": "șain",
    "shower": "șauăr",
    "silk-": "silc",
    "silver": "silvăr",
    "skin": "schin",
    "sky": "scai",
    "soft-touch": "soft taci",
    "sportswear": "sportsuer",
    "spray": "sprei",
    "spring": "spring",
    "stretch": "streci",
    "stripes": "straips",
    "strong": "strong",
    "studio": "stiudio",
    "sweatshirt": "suetșărt",
    "tech": "tec",
    "the": "dă",
    "trimmer": "trimăr",
    "trucker": "tracăr",
    "twist": "tuist",
    "unlimited": "anlimitid",
    "victory": "victori",
    "warm": "uorm",
    "watertight": "uotărtait",
    "western": "uestărn",
    "white": "uait",
    "women": "uimin",
    "woven": "uouvăn",
    "zest": "zest",
    "one": "uan",
    "on-ear": "on ir",
    "over-ear": "ouvăr ir",
    "in-ear": "in ir",
    "ipad": "aiped",
    "ios": "ai o es",
    "android": "endroid",
    "windows": "uindouz",
    "usb": "iu es bi",
    "usb-c": "iu es bi si",
    "usb-a": "iu es bi ei",
    "micro-usb": "maicro iu es bi",
    "hdmi": "eici di em ai",
    "spf": "es pi ef",
    "amoled": "amoled",
    "ldac": "el dac",
    "gan": "gan",
    "ghz": "ghigaherț",
    "hz": "herț",
    "mah": "mili amper oră",
    "bpa": "bi pi ei",
    "uva": "u ve a",
    "uvb": "u ve be",
    "upf": "iu pi ef",
    "oxford": "ocsfărd",
    "hobby": "hobi",
    "go": "gou",
    "me": "mi",
    "out": "aut",
    "of": "ov",
    "aeroready": "ero redi",
    "ai": "ei ai",
    "charging": "ciarjing",
    "click": "clic",
    "cocktailuri": "cocteiluri",
    "curry": "cari",
    "delivery": "delivări",
    "docked": "docd",
    "easy-switch": "izi suici",
    "ethernet": "ezărnet",
    "gaming": "gheiming",
    "gps": "ge pe es",
    "hands-free": "hends fri",
    "jack": "jec",
    "ketchup": "checeap",
    "layoutul": "leiautul",
    "layout": "leiaut",
    "lcd": "le ce de",
    "lightning": "laitning",
    "magspeed": "meg spid",
    "mousepad": "maus ped",
    "ok": "oche",
    "partyboost": "parti bust",
    "previous": "priviăs",
    "shave": "șeiv",
    "shea": "și",
    "software": "softuer",
    "stick": "stic",
    "stickul": "sticul",
    "switch": "suici",
    "thermo-signal": "termo signăl",
    "tweeter": "tuităr",
    "very": "veri",
    "weekend": "uichend",
    "weekendul": "uichendul",
    "yoga": "ioga",
    "finish": "finiș",
    "ck": "si chei",
    "mx": "em ics",
    "dpi": "de pe i",
}  # fmt: skip
# Multi-word names whose words are also Romanian (face, under, head...): matched whole.
ENGLISH_PHRASES = {
    "the north face": "dă nort feis", "under armour": "andăr armăr",
    "head & shoulders": "hed end șoldărs", "new york": "niu iorc",
    "yankee candle": "ienchi chendăl", "russell hobbs": "rasel hobs",
    "home & sport": "hom end sport", "fairy": "feri", "mr muscle": "mister masăl",
    "sport": "sport",
}  # fmt: skip
_PHRASE = re.compile(
    r"(?<![\w])("
    + "|".join(re.escape(k) for k in sorted(ENGLISH_PHRASES, key=len, reverse=True))
    + r")(?![\w])",
    re.IGNORECASE,
)
_ENGLISH = re.compile(r"[A-Za-z][A-Za-z'\-]*")


def ssml_body(text: str) -> str:
    """Escaped SSML: English words as `<sub alias>`, letter sizes as IPA phonemes."""
    tags = [
        (m.start(), m.end(), _sub(m[0], ENGLISH_PHRASES[m[0].lower()]))
        for m in _PHRASE.finditer(text)
    ]
    for m in _LETTER_SIZE.finditer(text):
        ipa = _LETTER_SIZES[m[0]]
        tags.append(
            (m.start(), m.end(), f'<phoneme alphabet="ipa" ph="{ipa}">{m[0]}</phoneme>')
        )
    for m in _ENGLISH.finditer(text):
        if any(a <= m.start() < b for a, b, _ in tags):
            continue
        alias = ENGLISH_WORDS.get(m[0].lower())
        base, _, suffix = m[0].lower().partition("-")
        if alias is None and suffix and base in ENGLISH_WORDS:
            alias = ENGLISH_WORDS[base] + suffix  # Mouse-ul → mausul
        if alias is not None:
            tags.append((m.start(), m.end(), _sub(m[0], alias)))
    out, last = [], 0
    for a, b, tag in sorted(tags):
        out.append(escape(text[last:a]))
        out.append(tag)
        last = b
    out.append(escape(text[last:]))
    return "".join(out)


def _sub(word: str, alias: str) -> str:
    return f'<sub alias="{escape(alias)}">{escape(word)}</sub>'


def provider_from_env(env: Mapping[str, str]) -> TtsProvider | None:
    key = env.get("AZURE_SPEECH_KEY", "").strip()
    region = env.get("AZURE_SPEECH_REGION", "").strip()
    if not key or not region or key == "change-me":
        return None
    voice = env.get("TTS_VOICE", "").strip() or DEFAULT_VOICE
    return AzureTtsProvider(key, region, voice)
