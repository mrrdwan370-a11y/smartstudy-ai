from django import template

from apps.web.ar import AR
from apps.web.dyn import dyn as _dyn

register = template.Library()


@register.simple_tag(takes_context=True)
def t(context, text):
    return AR.get(text, text) if context.get("lang") == "ar" else text


@register.filter
def tt(text, lang):
    return AR.get(text, text) if lang == "ar" else text


@register.filter
def pct(v):
    try:
        return round(float(v))
    except (TypeError, ValueError):
        return 0


@register.filter
def dyn(text, lang):
    return _dyn(text, lang)
