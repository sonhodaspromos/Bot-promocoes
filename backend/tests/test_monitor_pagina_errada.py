"""1ª rodada real: pulseira, colar e TV voltaram todos com R$ 3.739 (página de outro produto). Nunca aplicar isso."""
from app.servicos.monitor import leitura_suspeita

IT = {"titulo": "Pulseira Life Coração Em Prata 925", "preco_promocional": 295.0}


def test_pagina_de_outro_produto_nao_atualiza():
    d = {"titulo": "Ar Condicionado Hw Gree Gclassic Inverter 9000 Btu", "preco": 3739.0}
    assert "outro produto" in leitura_suspeita(IT, d)


def test_variacao_absurda_mesmo_produto_nao_atualiza():
    d = {"titulo": "Pulseira Life Coração em Prata 925 Feminina", "preco": 3739.0}
    assert "variação grande demais" in leitura_suspeita(IT, d)


def test_sem_titulo_na_pagina_nao_atualiza():
    assert leitura_suspeita(IT, {"titulo": None, "preco": 290.0})


def test_mesmo_produto_com_preco_plausivel_atualiza():
    assert leitura_suspeita(IT, {"titulo": "Pulseira Life Coração Em Prata 925 - Original", "preco": 279.9}) is None
    assert leitura_suspeita({**IT, "titulo": None}, {"titulo": "Qualquer", "preco": 300.0}) is None
