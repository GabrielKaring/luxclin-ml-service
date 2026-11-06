import argparse
from collections.abc import Callable, Sequence

import pytest

from app.core import cli_args
from app.core.cli_args import iso_date
from app.evaluation import parse_args as parse_args_da_avaliacao
from app.training.cli import parse_args as parse_args_do_treino


@pytest.mark.parametrize(
    "data",
    ["٢٠٢٦-٠٤-١٨", "٢٠٢٦-04-18", "2026-٠٤-18", "2026-04-١٨"],
    ids=["tudo_indo_arabico", "ano", "mes", "dia"],
)
def test_data_com_digitos_que_nao_sao_ascii_e_recusada_como_fora_do_formato(data: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError, match="fora do formato AAAA-MM-DD"):
        iso_date(data)


def parser_de_exemplo() -> argparse.ArgumentParser:
    parser: argparse.ArgumentParser = cli_args.NonExitingArgumentParser(prog="exemplo")
    parser.add_argument("--feature-date", type=iso_date, required=True)
    return parser


def test_ajuda_levanta_a_saida_com_status_0_e_imprime_o_uso_na_saida_padrao(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = parser_de_exemplo()

    with pytest.raises(cli_args.ArgumentParserExitError) as saida:
        parser.parse_args(["--help"])

    assert not isinstance(saida.value, SystemExit)
    assert saida.value.status == 0
    capturado = capsys.readouterr()
    assert capturado.out.startswith("usage: exemplo")
    assert capturado.err == ""


def test_argumento_invalido_levanta_a_saida_com_status_2_e_o_erro_do_argparse_no_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = parser_de_exemplo()

    with pytest.raises(cli_args.ArgumentParserExitError) as saida:
        parser.parse_args(["--feature-date", "20260418"])

    assert not isinstance(saida.value, SystemExit)
    assert saida.value.status == 2
    capturado = capsys.readouterr()
    assert capturado.out == ""
    assert capturado.err.startswith("usage: exemplo")
    assert (
        "exemplo: error: argument --feature-date: data fora do formato AAAA-MM-DD: '20260418'"
        in capturado.err
    )


@pytest.mark.parametrize(
    "parse_args",
    [parse_args_do_treino, parse_args_da_avaliacao],
    ids=["treino", "avaliacao"],
)
def test_parser_da_cli_levanta_a_saida_com_status_2_no_lugar_de_encerrar_o_processo(
    parse_args: Callable[[Sequence[str]], object],
) -> None:
    with pytest.raises(cli_args.ArgumentParserExitError) as saida:
        parse_args(["--feature-date", "20260418"])

    assert saida.value.status == 2
