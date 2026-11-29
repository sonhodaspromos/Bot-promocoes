"""Rodada real: o "preço de" veio 100x maior (R$ 34.999 para um tênis de R$ 261,99). Nunca mais."""
import pytest

from app.servicos.pagina_produto import extrair_produto

LD = '<script type="application/ld+json">{"@type":"Product","name":"Tênis","offers":{"price":261.99}}</script>'


def test_original_price_do_json_nao_vira_preco_de():
    d = extrair_produto(LD + '"original_price":34999')
    assert d["preco"] == 261.99 and d["preco_antigo"] is None


@pytest.mark.parametrize("rotulo", ["349 reais com 99 centavos", "349 reais e 99 centavos", "349 reais, 99 centavos",
                                    "349 reais 99 centavos", "R$ 349,99"])
def test_riscado_por_extenso_em_varias_formas(rotulo):
    d = extrair_produto(LD + f'<s aria-label="Antes: {rotulo}"></s>')
    assert d["preco_antigo"] == 349.99


def test_riscado_absurdo_e_descartado():
    d = extrair_produto(LD + '<s aria-label="Antes: 34999 reais"></s>')
    assert d["preco_antigo"] is None
