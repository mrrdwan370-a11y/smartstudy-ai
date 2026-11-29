from .ar import AR

SUPPORTED = ("en", "ar")


def translate(text, lang):
    return AR.get(text, text) if lang == "ar" else text


class LocaleMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        lang = request.session.get("lang") or request.COOKIES.get("lang")
        if not lang and request.user.is_authenticated:
            lang = request.user.language
        if not lang:
            lang = "ar" if "ar" in request.headers.get("Accept-Language", "")[:5].lower() else "en"
        request.lang = lang if lang in SUPPORTED else "en"
        return self.get_response(request)
