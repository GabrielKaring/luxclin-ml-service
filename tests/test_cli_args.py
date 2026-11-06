import argparse

import pytest

from app.core.cli_args import iso_date


@pytest.mark.parametrize(
    "data",
    ["٢٠٢٦-٠٤-١٨", "٢٠٢٦-04-18", "2026-٠٤-18", "2026-04-١٨"],
    ids=["tudo_indo_arabico", "ano", "mes", "dia"],
)
def test_data_com_digitos_que_nao_sao_ascii_e_recusada_como_fora_do_formato(data: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError, match="fora do formato AAAA-MM-DD"):
        iso_date(data)
