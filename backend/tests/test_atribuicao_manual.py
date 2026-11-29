"""Produção: links do Mercado Livre (cadastro manual da dona, meli.la) não eram aceitos por falta de ID no destino."""
from app.servicos.publicacao import cadastro_manual_da_dona
from app.servicos.validacao import validar_link
from dubles import RespostaFalsa, SessaoFalsa
from test_auditoria import cliente

PADRAO_ML = r"^https://(meli\.la/[A-Za-z0-9]+|mercadolivre\.com/sec/[A-Za-z0-9]+)"


def _validar(url, exigir):
    s = (SessaoFalsa().quando("GET", "meli.la/2xYz", RespostaFalsa(302, headers={"Location": "https://www.mercadolivre.com.br/p/MLB1"}))
         .quando("GET", "mercadolivre.com.br/p/MLB1", RespostaFalsa(200)))
    return validar_link(url, ["meli.la", "mercadolivre.com"], cliente(s, tentativas=1), padrao=PADRAO_ML,
                        dominios_destino=["mercadolivre.com.br"], parametros_afiliado=[], exigir_atribuicao=exigir,
                        resolver=lambda h: ["200.147.67.142"])


def test_manual_com_padrao_dispensa_id_mas_exige_formato():
    p = {"modo": "manual", "padrao": PADRAO_ML}
    assert cadastro_manual_da_dona(p)
    r = _validar("https://meli.la/2xYz", exigir=not cadastro_manual_da_dona(p))
    assert r.valido and not r.atribuicao                      # aceito, mas sem marcar atribuição verificada
    assert not _validar("https://www.mercadolivre.com.br/p/MLB1", exigir=False).valido   # link comum, sem afiliado


def test_loja_com_api_ou_sem_padrao_continua_exigindo_atribuicao():
    assert not cadastro_manual_da_dona({"modo": "real", "padrao": PADRAO_ML})
    assert not cadastro_manual_da_dona({"modo": "manual", "padrao": None})
    assert not _validar("https://meli.la/2xYz", exigir=True).valido
