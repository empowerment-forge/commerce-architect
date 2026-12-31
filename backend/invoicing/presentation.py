"""Display formatting shared by invoice documents and email."""


def display_number(number):
    return f"{number:06d}"


def display_rate(value):
    whole, fraction = f"{value:.4f}".split(".")
    return f"{whole}.{fraction.rstrip('0').ljust(2, '0')}"
