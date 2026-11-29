import random

BASE = "https://www.fundsexplorer.com.br/funds"


def fund_url(ticker: str) -> str:
    return f"{BASE}/{ticker.upper().removesuffix('.SA').lower()}"


def page(
    ticker: str,
    *,
    valor_patrimonial: str | None = "R$ 98,76",
    p_vp: str | None = "1,02",
    patrimonio_liquido: str | None = "1,5 B",
    dividend_yield: str | None = "9,15%",
    segmento: str | None = "Lajes Corporativas",
    gestor: str | None = "Gestora Sintética Ltda",
    gestor_link: bool = True,
    canonical: str | None = "",
) -> str:
    canonical_url = fund_url(ticker) if canonical == "" else canonical
    head = "" if canonical_url is None else f'<link rel="canonical" href="{canonical_url}">'
    boxes = []
    for label, value in (
        ("Valor Patrimonial", valor_patrimonial),
        ("P/VP", p_vp),
        ("Patrimônio Líquido", patrimonio_liquido),
        ("Dividend Yield", dividend_yield),
    ):
        if value is not None:
            boxes.append(f'<div class="indicators__box"><p>{label}</p><b>{value}</b></div>')
    if segmento is not None:
        boxes.append(f'<div class="basicInformation__grid__box"><p>Segmento</p><p>{segmento}</p></div>')
    if gestor is not None:
        inner = f'<a href="/managers/synthetic">{gestor}</a>' if gestor_link else gestor
        boxes.append(f'<div class="informations__adm__name">{inner}</div>')
    return f"<html><head>{head}</head><body>{''.join(boxes)}</body></html>"


def br_number(integer: int, cents: str = "", suffix: str = "") -> str:
    digits = f"{integer:,}".replace(",", ".")
    text = digits + (f",{cents}" if cents else "")
    return f"{text} {suffix}" if suffix else text


def seeded_values(count: int, seed: int = 20261121) -> list[str]:
    generator = random.Random(seed)
    values = []
    for _ in range(count):
        integer = generator.randrange(0, 10 ** generator.randint(1, 12))
        cents = "".join(generator.choice("0123456789") for _ in range(generator.randint(0, 6)))
        suffix = generator.choice(["", "", "", "M", "B"])
        values.append(br_number(integer, cents, suffix))
    return values
