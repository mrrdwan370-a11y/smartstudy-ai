import re

_AR_DIAC = re.compile(r"[\u064B-\u065F\u0670\u0640]")
STOP = set("the a an of and or to in is are was were be for on with as by at from that this it its into than then so if not no do does how what why when which who whom can could should would i you we they he she them his her our your their my me about over under between also but".split())
STOP_AR = set("في من على الى إلى عن مع هذا هذه ذلك التي الذي ان أن إن كان كانت هو هي هم ما ماذا كيف لماذا متى هل او أو و ثم لا لم لن قد كل بعد قبل".split())


def norm_ar(s):
    s = _AR_DIAC.sub("", s)
    return s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")


def tokens(text):
    out = []
    for w in re.findall(r"[\w\u0600-\u06FF]+", (text or "").lower()):
        w = norm_ar(w)
        if w in STOP or w in STOP_AR or len(w) < 2:
            continue
        if re.match(r"^[a-z]+$", w) and len(w) > 4:
            for suf in ("ing", "ed", "es", "s"):
                if w.endswith(suf) and len(w) - len(suf) >= 3:
                    w = w[: -len(suf)]
                    break
        elif w.startswith("ال") and len(w) > 4:
            w = w[2:]
        out.append(w)
    return out


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?؟])\s+|\n+", text or "") if len(s.strip()) > 25]
