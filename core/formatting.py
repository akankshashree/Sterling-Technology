"""
Shared formatting helpers: INR Indian digit grouping and DD-MM-YYYY dates.
"""
from decimal import Decimal, InvalidOperation


def format_inr(value, include_symbol=True):
    """Format a number using Indian digit grouping (e.g. ₹1,23,456.00)."""
    if value is None or value == '':
        return '₹0.00' if include_symbol else '0.00'
    try:
        dec = Decimal(str(value)).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError, TypeError):
        return str(value)

    negative = dec < 0
    dec = abs(dec)
    integer_part, frac_part = f'{dec:.2f}'.split('.')

    if len(integer_part) <= 3:
        grouped = integer_part
    else:
        last3 = integer_part[-3:]
        rest = integer_part[:-3]
        pairs = []
        while len(rest) > 2:
            pairs.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            pairs.append(rest)
        grouped = ','.join(reversed(pairs)) + ',' + last3

    prefix = '-' if negative else ''
    symbol = '₹' if include_symbol else ''
    return f'{prefix}{symbol}{grouped}.{frac_part}'
