"""Indian rupee formatting: 1234567.5 -> ₹12,34,567.50"""

from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


def format_inr(value) -> str:
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return ""
    sign = "−" if amount < 0 else ""
    amount = abs(amount).quantize(Decimal("0.01"))
    rupees, paise = f"{amount:.2f}".split(".")
    if len(rupees) > 3:
        head, tail = rupees[:-3], rupees[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        rupees = ",".join(groups) + "," + tail
    return f"{sign}₹{rupees}" + (f".{paise}" if paise != "00" else "")


@register.filter
def inr(value):
    return format_inr(value)
