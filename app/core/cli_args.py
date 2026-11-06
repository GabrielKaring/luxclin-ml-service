"""Os tipos de argumento compartilhados pelos comandos de linha de comando do serviço."""

import argparse
import re
from datetime import date
from pathlib import Path

_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def iso_date(raw: str) -> date:
    """Lê uma data AAAA-MM-DD, recusando outro formato e data inexistente."""
    if not _ISO_DATE.fullmatch(raw):
        raise argparse.ArgumentTypeError(f"data fora do formato AAAA-MM-DD: {raw!r}")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(f"data inexistente: {raw!r}") from None


def non_negative_int(raw: str) -> int:
    """Lê um inteiro em dígitos ASCII, sem sinal."""
    if not raw.isascii() or not raw.isdigit():
        raise argparse.ArgumentTypeError(f"inteiro não negativo esperado: {raw!r}")
    return int(raw)


def existing_directory(raw: str) -> Path:
    """Lê o caminho de um diretório que já existe."""
    path = Path(raw)
    if not path.is_dir():
        raise argparse.ArgumentTypeError(f"diretório inexistente: {raw!r}")
    return path
