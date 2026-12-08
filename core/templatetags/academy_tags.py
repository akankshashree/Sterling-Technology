from django import template
from core.formatting import format_inr

register = template.Library()


@register.filter(name='inr')
def inr_filter(value):
    return format_inr(value)


@register.filter(name='ddmmyyyy')
def ddmmyyyy_filter(value):
    if not value:
        return '—'
    return value.strftime('%d-%m-%Y')
