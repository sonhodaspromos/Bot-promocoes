"""Awin (rede de afiliados): feed de produtos, cupons da Offers API, Link Builder, comissões, atribuição pelo
link da rede, flag desligada por padrão e nome da loja na publicação. Tudo com dublês: integração real só é
aprovada pelo validar-integracoes com a conta da dona."""
from __future__ import annotations

import gzip
from datetime import datetime, timedelta, timezone

import pytest

from app.ambiente import Ambiente
from app.cliente_http import chamada_de_leitura
from app.config import Config
from app.erros import ErroConfiguracao, ErroIntegracao
from app.integracoes import registro
from app.integracoes.fontes.awin import AwinFonte, campanha_awin, item_comissao, ler_csv
from app.repositorio_memoria import MemoriaRepositorio
from app.servicos.busca import ServicoBusca
from app.servicos.validacao import validar_link
from dubles import RespostaFalsa, SessaoFalsa
from test_auditoria import cliente, novo_log

AGORA = datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc)
PUB = "123456"
LISTA = ('"Advertiser ID","Advertiser Name","Primary Region","Membership Status","Feed ID","Feed Name","Language",'
         '"Vertical","Last Imported","Last Checked","No of products","URL"\n'
         '17713,"Renner","BR","active",1,"Renner BR","pt","retail","","",3,"https://productdata.awin.com/datafeed/download/x/fid/1/"\n'
         '999,"Loja UK","GB","active",2,"UK","en","retail","","",3,"https://productdata.awin.com/datafeed/download/x/fid/2/"\n'
         '555,"Nao aprovada","BR","notjoined",3,"N","pt","retail","","",3,"https://productdata.awin.com/datafeed/download/x/fid/3/"\n'
         '777,"Fora do servidor","BR","active",4,"F","pt","retail","","",3,"https://golpe.example/feed.csv"\n')
FEED = ("aw_product_id,product_name,aw_deep_link,merchant_deep_link,merchant_image_url,search_price,rrp_price,"
        "currency,in_stock,merchant_name,merchant_id,ean,brand_name\n"
        "A1,Blusa Feminina Canelada,https://www.awin1.com/pclick.php?p=A1&a=123456&m=17713,https://www.lojasrenner.com.br/p/a1,"
        "https://img.renner/a1.jpg,59.90,99.90,BRL,1,Renner,17713,789,Renner\n"
        "A2,Calça Jeans Feminina,https://www.awin1.com/pclick.php?p=A2&a=123456&m=17713,https://www.lojasrenner.com.br/p/a2,"
        "http://img.renner/a2.jpg,129.90,,BRL,0,Renner,17713,,\n"
        "A3,Blusa em Dólar,https://www.awin1.com/pclick.php?p=A3,https://x,https://img/a3.jpg,10,,USD,1,Renner,17713,,\n")
PROGRAMAS = [{"id": 17713, "name": "Renner", "displayUrl": "https://www.lojasrenner.com.br"},
             {"id": 4040, "name": "Casas Bahia", "displayUrl": "https://www.casasbahia.com.br/"},
             {"id": None, "name": "sem id"}]


def sessao_awin(extra=None):
    s = (SessaoFalsa()
         .quando("GET", "/1/feedList", RespostaFalsa(200, conteudo=LISTA.encode()))
         .quando("GET", "/datafeed/download/x/fid/1/", RespostaFalsa(200, conteudo=gzip.compress(FEED.encode())))
         .quando("GET", f"/publishers/{PUB}/programmes", RespostaFalsa(200, json=PROGRAMAS)))
    for (metodo, trecho), resp in (extra or {}).items():
        s.quando(metodo, trecho, resp)
    return s


CHAVE = "178476f0c42e6831aaaa718d33458100"


def fonte(sessao, chave=CHAVE):
    return AwinFonte(PUB, "tok", chave, http=cliente(sessao, "awin", tentativas=1), relogio=lambda: AGORA.timestamp())


# ---------------------------------------------------------------- produtos do feed
def test_busca_no_feed_so_lojas_aprovadas_do_brasil_e_do_servidor_oficial():
    s = sessao_awin()
    f = fonte(s)
    ofertas = f.buscar("blusa", 10)
    assert [o.id_externo for o in ofertas] == ["A1"]           # A3 em dólar fica de fora
    o = ofertas[0]
    assert o.marketplace == "awin" and o.vendedor_nome == "Renner" and o.preco == 59.90
    assert o.preco_original == 99.90 and o.referencia_derivada   # preço SUGERIDO: nunca tratado como preço visto
    assert o.link_afiliado.startswith("https://www.awin1.com/") and o.loja_oficial is None
    urls = [c["url"] for c in s.chamadas]
    assert not any("fid/2" in u or "fid/3" in u or "golpe" in u for u in urls)
    assert all(c["headers"].get("Authorization") is None for c in s.chamadas if "productdata" in c["url"])
    # o catálogo é baixado uma vez por rodada
    f.buscar("calca jeans", 10)
    assert sum("fid/1" in u for u in [c["url"] for c in s.chamadas]) == 1


def test_produto_sem_estoque_e_imagem_sem_https():
    o = fonte(sessao_awin()).buscar("calça jeans", 10)[0]
    assert o.disponivel is False and o.imagem_url is None and o.preco_original is None and not o.referencia_derivada


def test_sem_chave_de_feed_nao_busca_produtos():
    s = sessao_awin()
    f = fonte(s, chave=None)
    assert f.suporta_busca is False and f.buscar("blusa") == [] and s.chamadas == []


def test_feed_grande_demais_e_ignorado(monkeypatch):
    import app.integracoes.fontes.awin as mod
    monkeypatch.setattr(mod, "MAX_FEED_BYTES", 50)
    with pytest.raises(ErroIntegracao):
        fonte(sessao_awin()).buscar("blusa")


def test_ler_csv_aceita_gzip_e_texto():
    assert ler_csv(b"A,B\n1,2\n") == [{"a": "1", "b": "2"}]
    assert ler_csv(gzip.compress(b"A,B\n1,2\n")) == [{"a": "1", "b": "2"}]


def test_publisher_id_precisa_ser_numero():
    with pytest.raises(ValueError):
        AwinFonte("abc", "tok")


# ---------------------------------------------------------------- lojas e link de afiliado
def test_lojas_aprovadas_e_dominios():
    f = fonte(sessao_awin())
    assert [l["nome"] for l in f.lojas()] == ["Renner", "Casas Bahia"]
    assert f.dominios_lojas() == ["lojasrenner.com.br", "casasbahia.com.br"]


def test_link_builder_so_para_loja_aprovada():
    s = sessao_awin({("POST", "/linkbuilder/generate"): RespostaFalsa(200, json={
        "url": "https://www.awin1.com/cread.php?awinmid=17713&awinaffid=123456&ued=x"})})
    f = fonte(s)
    assert f.gerar_link_afiliado("https://www.lojasrenner.com.br/p/a1").startswith("https://www.awin1.com/cread.php")
    post = next(c for c in s.chamadas if c["metodo"] == "POST")
    assert post["json"]["advertiserId"] == 17713 and post["headers"]["Authorization"] == "Bearer tok"
    assert f.gerar_link_afiliado("https://www.magazineluiza.com.br/p") is None


# ---------------------------------------------------------------- cupons e promoções
def test_offers_api_vira_campanhas_com_codigo_no_titulo():
    dados = {"data": [
        {"promotionId": 1, "type": "voucher", "title": "20% em blusas", "advertiser": {"id": 17713, "name": "Renner", "joined": True},
         "voucher": {"code": "BLUSA20"}, "urlTracking": "https://www.awin1.com/cread.php?awinmid=17713&awinaffid=123456",
         "startDate": "2026-11-20T00:00:00", "endDate": "2026-12-05T23:59:59"},
        {"promotionId": 2, "type": "promotion", "title": "Vencida", "advertiser": {"name": "Renner"},
         "urlTracking": "https://www.awin1.com/cread.php?x", "endDate": "2026-11-01"},
        {"promotionId": 3, "type": "promotion", "title": "Sem link", "advertiser": {"name": "Renner"}, "endDate": "2026-12-30"},
        {"promotionId": 4, "type": "promotion", "title": "Frete grátis", "advertiser": {"name": "Casas Bahia", "joined": True},
         "urlTracking": "https://www.awin1.com/cread.php?awinmid=4040", "endDate": "2026-12-10"}]}
    s = SessaoFalsa().quando("POST", f"/publisher/{PUB}/promotions", RespostaFalsa(200, json=dados))
    camps = fonte(s).campanhas(10)
    assert [c.id_externo for c in camps] == ["awin-1", "awin-4"]
    assert camps[0].titulo == "Renner: 20% em blusas · cupom BLUSA20" and camps[0].marketplace == "awin"
    assert camps[1].titulo == "Casas Bahia: Frete grátis"
    corpo = s.chamadas[0]["json"]
    assert corpo["filters"]["membership"] == "joined" and corpo["filters"]["regionCodes"] == ["BR"]


def test_campanha_de_loja_nao_aprovada_e_ignorada():
    p = {"promotionId": 9, "title": "X oferta", "advertiser": {"name": "Y", "joined": False},
         "urlTracking": "https://www.awin1.com/cread.php?x", "endDate": "2026-12-30"}
    assert campanha_awin(p, AGORA) is None


# ---------------------------------------------------------------- comissões
def test_comissoes_em_blocos_de_31_dias_e_status():
    trans = [{"id": 11, "advertiserId": 17713, "advertiserName": "Renner", "commissionStatus": "approved",
              "commissionAmount": {"amount": 3.5, "currency": "BRL"}, "saleAmount": {"amount": 120, "currency": "BRL"},
              "transactionDate": "2026-11-20T10:00:00"},
             {"id": 12, "commissionStatus": "declined", "commissionAmount": {"amount": 1, "currency": "BRL"},
              "saleAmount": {"amount": 30}, "transactionDate": "2026-11-21T10:00:00"},
             {"id": 13, "commissionStatus": "pending", "commissionAmount": {"amount": 1, "currency": "EUR"}}]
    s = SessaoFalsa().quando("GET", f"/publishers/{PUB}/transactions/", RespostaFalsa(200, json=trans))
    itens = fonte(s).comissoes(AGORA - timedelta(days=90), AGORA)
    gets = [c for c in s.chamadas if "transactions" in c["url"]]
    assert len(gets) == 3   # 90 dias = 3 chamadas de até 31 dias
    for c in gets:
        ini = datetime.fromisoformat(c["params"]["startDate"])
        fim = datetime.fromisoformat(c["params"]["endDate"])
        assert fim - ini < timedelta(days=31)
    primeiro = [i for i in itens if i["referencia_externa"] == "awin-11"][0]
    assert primeiro["status"] == "confirmada" and primeiro["valor_comissao"] == 3.5 and primeiro["valor_venda"] == 120
    assert item_comissao(trans[1])["status"] == "cancelada"
    assert item_comissao(trans[2]) is None    # outra moeda: não converte nem inventa valor


# ---------------------------------------------------------------- teste da credencial e modo somente leitura
def test_testar_confere_que_o_token_acessa_o_publisher():
    ok = sessao_awin().quando("GET", "api.awin.com/accounts", RespostaFalsa(200, json={"accounts": [{"accountId": 123456}]}))
    texto = fonte(ok).testar()
    assert "REAL" in texto and "2 loja(s) aprovada(s): Renner, Casas Bahia" in texto and "1 feed(s)" in texto
    assert "amostra Renner: 2 de 3 produto(s) lidos" in texto
    assert all(c["metodo"] == "GET" for c in ok.chamadas)
    outro = SessaoFalsa().quando("GET", "api.awin.com/accounts", RespostaFalsa(200, json={"accounts": [{"accountId": 1}]}))
    with pytest.raises(ErroIntegracao):
        fonte(outro).testar()


def test_somente_leitura_permite_offers_api_e_bloqueia_link_builder():
    assert chamada_de_leitura("POST", f"https://api.awin.com/publisher/{PUB}/promotions", {})
    assert not chamada_de_leitura("POST", f"https://api.awin.com/publishers/{PUB}/linkbuilder/generate", {})
    assert not chamada_de_leitura("POST", f"https://api.awin.com/publisher/{PUB}/promotions/../linkbuilder", {})


# ---------------------------------------------------------------- atribuição pelo link da rede
REDE = ["awin1.com", "tidd.ly"]


def _redir(para):
    return RespostaFalsa(302, headers={"Location": para})


def _validar(sessao, **kw):
    kw.setdefault("resolver", lambda host: ["200.147.67.142"])
    return validar_link("https://tidd.ly/3AbC9xY", REDE, cliente(sessao, tentativas=1), dominios_destino=["lojasrenner.com.br"],
                        parametros_afiliado=["awinaffid"], id_afiliado=PUB, exigir_atribuicao=True, **kw)


def test_atribuicao_comprovada_no_link_da_rede():
    s = (SessaoFalsa().quando("GET", "tidd.ly/3AbC9xY", _redir("https://www.awin1.com/cread.php?awinmid=17713&awinaffid=123456&ued=x"))
         .quando("GET", "www.awin1.com/cread.php", _redir("https://www.lojasrenner.com.br/p/a1?awc=17713_1_abc"))
         .quando("GET", "lojasrenner.com.br/p/a1", RespostaFalsa(200)))
    r = _validar(s, atribuicao_no_caminho=True)
    assert r.valido and r.atribuicao, r.motivo
    # sem a regra da rede, o parâmetro não está na página final: a atribuição não é comprovada
    s.chamadas.clear()
    assert not _validar(s).valido


def test_id_de_outra_conta_no_link_da_rede_e_recusado():
    s = (SessaoFalsa().quando("GET", "tidd.ly/3AbC9xY", _redir("https://www.awin1.com/cread.php?awinmid=17713&awinaffid=999999"))
         .quando("GET", "www.awin1.com/cread.php", _redir("https://www.lojasrenner.com.br/p/a1"))
         .quando("GET", "lojasrenner.com.br/p/a1", RespostaFalsa(200)))
    r = _validar(s, atribuicao_no_caminho=True)
    assert not r.valido and "outra conta" in r.motivo


def test_parametro_fora_da_rede_nao_conta_como_atribuicao():
    s = (SessaoFalsa().quando("GET", "tidd.ly/3AbC9xY", _redir("https://www.awin1.com/cread.php?awinmid=17713"))
         .quando("GET", "www.awin1.com/cread.php", _redir("https://www.lojasrenner.com.br/p/a1?awinaffid=123456"))
         .quando("GET", "lojasrenner.com.br/p/a1", RespostaFalsa(200)))
    r = _validar(s, atribuicao_no_caminho=True)
    assert not r.valido and "identificador de afiliado" in r.motivo


def test_link_da_rede_que_termina_fora_das_lojas_aprovadas_e_recusado():
    s = (SessaoFalsa().quando("GET", "tidd.ly/3AbC9xY", _redir("https://www.awin1.com/cread.php?awinaffid=123456"))
         .quando("GET", "www.awin1.com/cread.php", _redir("https://outra-loja.com.br/p")))
    r = _validar(s, atribuicao_no_caminho=True)
    assert not r.valido and "outra-loja.com.br" in r.motivo


# ---------------------------------------------------------------- registro e ambiente
def _config(**cred):
    return Config("https://x.supabase.co", "chave-servico-123", credenciais=cred)


def test_registro_monta_awin_com_credenciais_e_feed_opcional():
    integ = registro.montar(_config(awin={"PUBLISHER_ID": PUB, "TOKEN": "tok"}))
    assert isinstance(integ.fontes["awin"], AwinFonte) and integ.fontes["awin"].suporta_busca is False
    integ = registro.montar(_config(awin={"PUBLISHER_ID": PUB, "TOKEN": "tok"}, awin_feed={"FEED_KEY": CHAVE}))
    assert integ.fontes["awin"].suporta_busca is True
    assert "awin" not in registro.montar(_config()).fontes


def test_producao_com_awin_ativa_sem_credencial_bloqueia():
    with pytest.raises(ErroConfiguracao, match="awin"):
        registro.montar(_config(), ambiente=Ambiente("producao", ativas=["awin"]))


def test_credenciais_da_awin_sao_mascaradas():
    cfg = _config(awin={"PUBLISHER_ID": PUB, "TOKEN": "token-secreto"}, awin_feed={"FEED_KEY": "chave-do-feed"})
    assert "token-secreto" in cfg.segredos and "chave-do-feed" in cfg.segredos


# ---------------------------------------------------------------- busca com flag, lojas e nome na publicação
def test_busca_awin_so_com_flag_e_grava_a_loja_do_produto():
    repo = MemoriaRepositorio()
    repo.definir_modo("marketplaces", "awin", "real")
    for i, c in enumerate(repo.t["categorias"]):
        c["palavras_chave"], c["ativa"] = (["blusa"], True) if i == 0 else (c["palavras_chave"], False)
    cfg = repo.configuracoes()
    s = sessao_awin()
    ServicoBusca(repo, {"awin": fonte(s)}, novo_log()).executar(cfg)
    assert s.chamadas == []                                     # flag desligada: nem acessa a Awin
    repo.config["recursos.fonte_awin"] = True
    repo.config["filtros.desconto_minimo"] = 0
    _, novas = ServicoBusca(repo, {"awin": fonte(s)}, novo_log()).executar(repo.configuracoes())
    assert novas == 1
    mkt = next(m for m in repo.t["marketplaces"] if m["codigo"] == "awin")
    assert mkt["dominios_destino"] == ["lojasrenner.com.br", "casasbahia.com.br"] and mkt["id_afiliado"] == PUB
    promo = repo.t["promocoes"][-1]
    assert repo.dados_publicacao(promo["id"])["marketplace_nome"] == "Renner"


def test_cupom_da_awin_nao_gera_sugestao_de_produto_de_outra_loja():
    from app.servicos.cupons import ServicoCupons
    from app.modelos import Cupom
    repo = MemoriaRepositorio()
    cupom = Cupom(id=1, marketplace="awin", titulo="Renner: 20%", fim_em=AGORA + timedelta(days=3),
                  codigo="BLUSA20", palavras_chave=["blusa"])
    repo.cupons_vigentes = lambda: [cupom]
    chamado = []
    repo.candidatos_para_cupom = lambda c, n: chamado.append(c) or []
    cfg = repo.configuracoes()
    cfg["cupons.ativo"] = cfg["cupons.sugerir_produtos"] = True
    assert ServicoCupons(repo, {}, None, novo_log()).sugerir_produtos(cfg) == 0 and chamado == []


def test_campanhas_da_awin_so_com_flag():
    from app.servicos.cupons import ServicoCupons

    class F:
        suporta_campanhas = True
        chamadas = 0

        def campanhas(self, n):
            F.chamadas += 1
            return []

    repo = MemoriaRepositorio()
    cfg = repo.configuracoes()
    cfg["cupons.ativo"] = cfg["cupons.buscar_campanhas"] = True
    ServicoCupons(repo, {"awin": F()}, None, novo_log(), relogio=lambda: AGORA).sincronizar_campanhas(cfg)
    assert F.chamadas == 0
    cfg["recursos.fonte_awin"] = True
    ServicoCupons(repo, {"awin": F()}, None, novo_log(), relogio=lambda: AGORA).sincronizar_campanhas(cfg)
    assert F.chamadas == 1


# ---------------------------------------------------------------- formato atual da tela da Awin
def test_lista_de_feeds_no_formato_atual_com_chave_ou_link_inteiro():
    f = fonte(SessaoFalsa())
    assert f.url_lista_feeds() == f"https://ui.awin.com/productdata-darwin-download/publisher/{PUB}/{CHAVE}/1/feedList"
    link = f"https://ui.awin.com/productdata-darwin-download/publisher/{PUB}/{CHAVE}/1/feedList"
    assert fonte(SessaoFalsa(), chave=link).url_lista_feeds() == link
    antigo = f"https://productdata.awin.com/datafeed/list/apikey/{CHAVE}"
    assert fonte(SessaoFalsa(), chave=antigo).url_lista_feeds() == antigo


@pytest.mark.parametrize("ruim", [
    f"https://ui.awin.com/productdata-darwin-download/publisher/999/{CHAVE}/1/feedList",   # outra conta
    "https://golpe.example/feedList", "curta", "chave com espaço e ponto.123456789"])
def test_chave_ou_link_de_feed_invalido_e_recusado(ruim):
    with pytest.raises(ErroIntegracao):
        fonte(SessaoFalsa(), chave=ruim).url_lista_feeds()


def test_feed_no_formato_google_monta_o_link_com_o_seu_id():
    lista = LISTA.replace("https://productdata.awin.com/datafeed/download/x/fid/1/",
                          "https://ui.awin.com/productdata-darwin-download/x/fid/1/")
    feed = ("id,title,link,image_link,price,sale_price,availability,brand,gtin\n"
            "G1,Tênis Nike Revolution,https://www.nike.com.br/p/g1,https://img.nike/g1.jpg,399.99 BRL,279.99 BRL,in stock,Nike,123\n"
            "G2,Tênis Nike Esgotado,https://www.nike.com.br/p/g2,https://img.nike/g2.jpg,199.99 BRL,,out of stock,Nike,\n"
            "G3,Tênis Nike Dólar,https://www.nike.com.br/p/g3,https://img/g3.jpg,50.00 USD,,in stock,Nike,\n")
    s = (SessaoFalsa().quando("GET", "/1/feedList", RespostaFalsa(200, conteudo=lista.encode()))
         .quando("GET", "/productdata-darwin-download/x/fid/1/", RespostaFalsa(200, conteudo=feed.encode())))
    ofertas = {o.id_externo: o for o in fonte(s).buscar("tenis nike", 10)}
    assert set(ofertas) == {"G1", "G2"}
    o = ofertas["G1"]
    assert o.preco == 279.99 and o.preco_original == 399.99 and o.referencia_derivada
    assert o.link_afiliado == ("https://www.awin1.com/cread.php?awinmid=17713&awinaffid=123456"
                               "&ued=https%3A%2F%2Fwww.nike.com.br%2Fp%2Fg1")
    assert o.vendedor_nome == "Renner" and o.url_produto == "https://www.nike.com.br/p/g1"
    assert ofertas["G2"].disponivel is False and ofertas["G2"].preco_original is None


# ---------------------------------------------------------------- link do feed (pclick.php) e conferência pelo feed
def test_link_do_feed_pclick_comprova_atribuicao_pelo_parametro_a():
    s = (SessaoFalsa().quando("GET", "www.awin1.com/pclick.php", _redir("https://www.lojasrenner.com.br/p/a1?awc=17713_1"))
         .quando("GET", "lojasrenner.com.br/p/a1", RespostaFalsa(200)))
    r = validar_link("https://www.awin1.com/pclick.php?p=A1&a=123456&m=17713", REDE, cliente(s, tentativas=1),
                     padrao=r"^https://(www\.awin1\.com/(cread|pclick)\.php\?\S+|tidd\.ly/[A-Za-z0-9]+)",
                     dominios_destino=["lojasrenner.com.br"], parametros_afiliado=["awinaffid", "a"], id_afiliado=PUB,
                     exigir_atribuicao=True, atribuicao_no_caminho=True, resolver=lambda h: ["200.147.67.142"])
    assert r.valido and r.atribuicao, r.motivo


def test_consultar_pelo_feed():
    f = fonte(sessao_awin())
    assert f.suporta_consulta
    o = f.consultar("A1")
    assert o.preco == 59.90 and o.disponivel
    assert f.consultar("NAO-EXISTE") is None          # todos os feeds lidos e o produto sumiu: indisponível


def test_consultar_com_feed_faltando_nao_declara_indisponivel():
    lista = LISTA.replace("Fora do servidor", "Outra").replace("https://golpe.example/feed.csv",
                                                               "https://productdata.awin.com/datafeed/download/x/fid/4/")
    s = (SessaoFalsa().quando("GET", "/1/feedList", RespostaFalsa(200, conteudo=lista.encode()))
         .quando("GET", "/datafeed/download/x/fid/1/", RespostaFalsa(200, conteudo=FEED.encode()))
         .quando("GET", "/datafeed/download/x/fid/4/", RespostaFalsa(500)))
    f = fonte(s)
    assert f.consultar("A1").preco == 59.90
    with pytest.raises(ErroIntegracao):
        f.consultar("NAO-EXISTE")


def test_consultar_sem_chave_ou_feed_vazio_levanta_erro():
    with pytest.raises(ErroIntegracao):
        fonte(SessaoFalsa(), chave=None).consultar("A1")
    vazio = SessaoFalsa().quando("GET", "/1/feedList", RespostaFalsa(200, conteudo=b'"URL"\n'))
    with pytest.raises(ErroIntegracao):
        fonte(vazio).consultar("A1")


def test_monitor_confere_oferta_da_fila_da_awin_pelo_feed():
    from app.servicos.monitor import ServicoMonitor
    repo = MemoriaRepositorio()
    for i, c in enumerate(repo.t["categorias"]):
        c["palavras_chave"], c["ativa"] = (["blusa"], True) if i == 0 else (c["palavras_chave"], False)
    repo.config["recursos.fonte_awin"] = True
    repo.config["filtros.desconto_minimo"] = 0
    repo.definir_modo("marketplaces", "awin", "real")
    ServicoBusca(repo, {"awin": fonte(sessao_awin())}, novo_log()).executar(repo.configuracoes())
    prod = next(p for p in repo.t["produtos"] if p["id_externo"] == "A1")
    prod["verificado_em"] = None
    prod["preco_atual"] = 70.0                     # o feed de hoje diz 59,90
    feed_novo = FEED.replace(",59.90,99.90,", ",55.00,99.90,")
    s = (SessaoFalsa().quando("GET", "/1/feedList", RespostaFalsa(200, conteudo=LISTA.encode()))
         .quando("GET", "/datafeed/download/x/fid/1/", RespostaFalsa(200, conteudo=feed_novo.encode())))
    feitas = ServicoMonitor(repo, {"awin": fonte(s)}, novo_log())._conferir_fila(repo.configuracoes(), 50)
    assert feitas >= 1 and prod["preco_atual"] == 55.0 and prod["verificado_em"] is not None
    promo = next(p for p in repo.t["promocoes"] if p["produto_id"] == prod["id"])
    assert promo["preco_promocional"] == 55.0
