"""Os tipos de argumento compartilhados pelos comandos de linha de comando do serviço."""

import argparse
import re
from datetime import date
from pathlib import Path
from typing import NoReturn

_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


class ArgumentParserExitError(Exception):
    """A saída que o argparse pediria, com o código, no lugar do `SystemExit`."""

    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status


class NonExitingArgumentParser(argparse.ArgumentParser):
    """O `ArgumentParser` que, no `--help` e no erro de uso, levanta `ArgumentParserExitError`."""

    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        if message:
            self._print_message(message)
        raise ArgumentParserExitError(status)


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
