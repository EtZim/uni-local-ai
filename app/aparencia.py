"""Expressões vindas das respostas da IA. Nenhuma entrada do usuário é um editor."""
from dataclasses import dataclass
import json
import re
import unicodedata

DEFAULT_COUNT = 720
MAX_COUNT = 4096

@dataclass(frozen=True)
class Appearance:
    layout: str = "galaxia"
    palette: tuple = ()
    duration: float = 2.65
    speed: float = 1.0
    pulse: float = 0.0

DEFAULT_APPEARANCE = Appearance()

# Uma expressão seleciona uma animação interna. Não aceitar parâmetros editáveis.
CUES = {
    "coracao": ("❤♥💕💖💗💓💞💝💘💟❣😍🥰😘😻🫶🧡💛💚💙💜🤍🤎🖤🩷🩵🩶🤗",
                "amor carinho afeto gratidao apaixonado coracao heart love hug affectionate"),
    "sorriso": ("😊🙂😃😀😄☺😇😺😁", "alegria feliz contente sorriso sorrindo happy smile joy"),
    "risada": ("😆😂🤣😅😹", "riso risada risos gargalhada laugh laughing joy_face"),
    "piscada": ("😉😜", "piscar piscada wink"),
    "triste": ("😔😞😢😭🥺😥😿☹🙁😓💔", "triste tristeza choro sad crying"),
    "preocupado": ("😟😰😨😧😬😕😣", "preocupacao preocupado preocupada concerned worry worried"),
    "surpresa": ("😮😲😯😱🤯😳", "surpreso surpresa espanto uau surprised surprise wow"),
    "calma": ("😌😴🧘", "calma calmo paz sereno serenidade calm relaxed"),
    "raiva": ("😡😠🤬😤", "irritado irritacao raiva bravo angry anger"),
    "neutro": ("😐😑", "neutro neutra neutral"),
    "duvida": ("🤔🧐❓❔", "duvida curioso curiosa curiosidade pensando curious thinking question"),
    "estrela": ("⭐🌟✨💫🤩🏆", "estrela brilho encanto admiracao orgulho star sparkle admiration"),
    "ideia": ("💡", "ideia inspiracao idea lightbulb"),
    "flor": ("🌷🌹🌺🌻🌼🌸💐🪷", "flor delicadeza flower"),
    "explosao": ("🎉🎊🥳🎆🎇", "festa comemoracao celebracao parabens explosao party celebration"),
    "infinito": ("♾", "infinito infinity"),
    "positivo": ("👍✅✔☑👌", "ok positivo certo aprovado sucesso check yes"),
}
EMOJI = {}
NAMED = {}
for shape,(symbols,words) in CUES.items():
    for symbol in symbols:
        EMOJI.setdefault(symbol,shape)
    for word in words.split():
        NAMED[word] = shape
    NAMED[shape] = shape

ASCII = {"<3":"coracao",":)":"sorriso",":-)":"sorriso",":D":"risada",":-D":"risada",
         ";)":"piscada",";-)":"piscada",":(":"triste",":-(":"triste",
         ":o":"surpresa",":O":"surpresa",":|":"neutro","^_^":"sorriso"}
def _normalize(value):
    return "".join(c for c in unicodedata.normalize("NFD",value.casefold().strip())
                   if not unicodedata.combining(c) and c not in "\ufe0e\ufe0f")

def _find(key):
    if not isinstance(key,str):
        return None
    key=_normalize(key)
    return NAMED.get(key) or EMOJI.get(key) or ASCII.get(key.upper())

# Comandos antigos são consumidos antes da fala. Só o significado da expressão
# é considerado, mesmo que um modelo antigo ainda envie cores ou coordenadas.
_MARKERS = re.compile(
    r"(?P<long>\[\[\s*uni\s*\]\])(?P<payload>.*?)(?:\[\[\s*/\s*uni\s*\]\]|\Z)"
    r"|\[\[\s*(?P<prefix>(?:uni|express[aã]o|expression|emo[cç][aã]o|emotion)\s*[:|=]\s*)?"
    r"(?P<tag>[^\[\]\r\n]{1,128}?)\s*\]\]"
    r"|(?P<emoji>["+re.escape("".join(EMOJI))+r"]\ufe0f?)"
    r"|(?P<ascii>(?<!\d)(?:"+ "|".join(map(re.escape,ASCII))+r")(?!\w))"
    r"|(?P<short>(?<![:/\w]):[a-z_]{2,24}:(?!\w))",re.S|re.I)
_BROKEN = re.compile(r"\[\[\s*(?:(?:uni|express[aã]o|expression|emo[cç][aã]o|emotion)\s*[:|=][^\n]*|/?\s*(?:u|un|uni)\s*\]?\s*\Z)",re.I)

def extract_expressions(answer):
    """Lê na ordem da resposta. Emojis ficam no chat, marcações de controle não."""
    result=[]
    def add(shape):
        if shape and (not result or result[-1]!=shape) and len(result)<8:
            result.append(shape)
    def token(m):
        if m["long"]:
            p=m["payload"].strip()
            if not m[0].rstrip().endswith("]]"):
                return ""
            if p.startswith("{"):
                try:
                    obj=json.loads(p)
                    if isinstance(obj,dict):
                        for key in ("expression","expressao","expressão","emotion","layout","forma","form","shape"):
                            if key in obj:
                                add(_find(obj[key]))
                                break
                except (ValueError,TypeError,RecursionError,OverflowError):
                    pass
            else:
                add(_find(p))
            return ""
        if m["tag"] is not None:
            name = re.split(r"[,;|:]",m["tag"],maxsplit=1)[0].strip()
            shape=_find(name)
            if shape:
                add(shape)
            if shape or m["prefix"] or name.casefold()=="/uni":
                return ""
            return m[0]
        if m["short"]:
            cue=_find(m[0][1:-1])
            add(cue)
            return "" if cue else m[0]
        add(ASCII.get(m[0].upper()) if m["ascii"] else EMOJI.get(m[0][0]))
        return m[0]
    text=str(answer or "")
    text=_MARKERS.sub(token,text)
    text=_BROKEN.sub("",text)
    text=re.sub(r"\x60{3}(?:json)?\s*\x60{3}", "", text, flags=re.I).strip()
    return tuple(Appearance(name) for name in result),text
