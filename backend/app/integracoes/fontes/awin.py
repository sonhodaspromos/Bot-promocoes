"""Awin · rede de afiliados (várias lojas num só programa) — APIs oficiais do afiliado (publisher).

O que é usado (tudo oficial, documentado em help.awin.com/apidocs):
  * GET  api.awin.com/accounts                                    teste da credencial (somente leitura)
  * GET  api.awin.com/publishers/{id}/programmes?relationship=joined   lojas em que você foi aprovada
  * POST api.awin.com/publisher/{id}/promotions                   Offers API: promoções e cupons (só leitura)
  * POST api.awin.com/publishers/{id}/linkbuilder/generate        Link Builder: link de afiliado de uma página
  * GET  api.awin.com/publishers/{id}/transactions/               comissões (no máximo 31 dias por chamada)
  * Create-a-Feed: lista dos feeds de produtos. Formato atual da tela da Awin:
      ui.awin.com/productdata-darwin-download/publisher/{id}/{chave}/1/feedList
    (o formato antigo productdata.awin.com/datafeed/list/apikey/{chave} também é aceito). Na credencial
    pode ir só a chave ou o link inteiro mostrado em "Download da Lista de Feed".
    (a chave do feed é OUTRA, diferente do token da API; sem ela a fonte não busca produtos, só cupons e comissões)

Autenticação da API: cabeçalho `Authorization: Bearer <token>` (token criado no painel da Awin).

Todas as lojas da Awin ficam no marketplace `awin`; o nome da loja de cada produto (ex.: Renner) vai em
`vendedor_nome` e é ele que aparece na arte e no texto. "Preço de" do feed (rrp_price) é preço SUGERIDO,
não um preço visto na loja: entra como referência derivada (o motor de inteligência não o trata como prova).

ATENÇÃO: implementado conforme a documentação pública e testado só com dublês. NÃO está validado com
credenciais reais — só considere funcional depois do `validar-integracoes` aprovado com a sua conta.
"""
from __future__ import annotations

import csv
import gzip
import io
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlparse

from ...cliente_http import ClienteHTTP
from ...erros import ErroIntegracao
from ...modelos import CampanhaEncontrada, OfertaEncontrada
from ..base import REAL, FonteOfertas

API = "https://api.awin.com"
FEEDS = "https://productdata.awin.com"
FEEDS_NOVO = "https://ui.awin.com/productdata-darwin-download/publisher"
ORIGENS_FEED = ("https://productdata.awin.com/", "https://ui.awin.com/productdata-darwin-download/")
MAX_FEED_BYTES = 40 * 1024 * 1024        # feed maior que isso é ignorado (não baixa catálogos gigantes)
MAX_PRODUTOS_FEED = 300_000
MAX_LOJAS = 20                           # marketplaces.dominios_destino aceita até 20 domínios
DIAS_POR_CHAMADA = 31                    # limite da API de transações


def _num(v):
    try:
        texto = re.sub(r"(?i)\b(BRL|R\$)\b", "", str(v)).replace("R$", "").strip().replace(" ", "")
        if "," in texto and "." in texto:
            texto = texto.replace(".", "").replace(",", ".")
        elif "," in texto:
            texto = texto.replace(",", ".")
        n = float(texto)
        return n if n == n else None   # descarta NaN
    except (TypeError, ValueError):
        return None


def _normalizar(t: str) -> str:
    from ...servicos.inteligencia import normalizar_titulo
    return normalizar_titulo(t)


def _dominio(url: str | None) -> str | None:
    h = (urlparse(url or "").hostname or "").lower()
    if not h or "." not in h:
        return None
    return h[4:] if h.startswith("www.") else h


def _data(texto) -> datetime | None:
    if not texto:
        return None
    t = str(texto).strip().replace("Z", "+00:00")
    try:
        d = datetime.fromisoformat(t if "T" in t or " " in t else t + "T23:59:59")
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone(timedelta(hours=-3)))


def ler_csv(dados: bytes) -> list[dict]:
    """CSV (comprimido ou não) → linhas com cabeçalho em minúsculas."""
    if dados[:2] == b"\x1f\x8b":
        dados = gzip.decompress(dados)
    texto = dados.decode("utf-8-sig", "replace")
    leitor = csv.DictReader(io.StringIO(texto))
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in linha.items()} for linha in leitor]


class AwinFonte(FonteOfertas):
    codigo = "awin"
    modo = REAL
    # consulta = procurar o produto no feed baixado nesta rodada (sem chamada extra). Só vale com a chave do feed.
    suporta_comissoes = True
    suporta_campanhas = True

    def __init__(self, publisher_id: str, token: str, chave_feed: str | None = None,
                 http: ClienteHTTP | None = None, relogio=time.time):
        if not str(publisher_id).strip().isdigit():
            raise ValueError("AWIN_PUBLISHER_ID deve ser o número do seu ID de afiliado na Awin")
        self.publisher_id = str(publisher_id).strip()
        self.token = token
        self.chave_feed = chave_feed or None
        self.http = http or ClienteHTTP("awin")
        self.relogio = relogio
        self.suporta_busca = bool(self.chave_feed)
        self.suporta_consulta = bool(self.chave_feed)
        self._feeds_incompletos = False
        self._indice: dict[str, dict] | None = None
        self._lojas: list[dict] | None = None
        self._catalogo: list[dict] | None = None

    # ------------------------------------------------------------ chamadas
    def _cab(self) -> dict:
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}

    def _get(self, caminho: str, **params):
        try:
            return self.http.get(API + caminho, headers=self._cab(), params=params or None).json()
        except ValueError as e:
            raise ErroIntegracao("Awin respondeu algo que não é JSON", servico="awin") from e

    def _post(self, caminho: str, corpo: dict):
        try:
            return self.http.post(API + caminho, headers=self._cab(), json=corpo).json()
        except ValueError as e:
            raise ErroIntegracao("Awin respondeu algo que não é JSON", servico="awin") from e

    # ------------------------------------------------------------ lojas aprovadas
    def lojas(self) -> list[dict]:
        """Programas em que a conta foi aprovada (Brasil): id, nome e domínio do site."""
        if self._lojas is None:
            dados = self._get(f"/publishers/{self.publisher_id}/programmes", relationship="joined", countryCode="BR")
            lojas = []
            for p in dados if isinstance(dados, list) else []:
                if not p.get("id") or not p.get("name"):
                    continue
                lojas.append({"id": str(p["id"]), "nome": str(p["name"])[:120], "dominio": _dominio(p.get("displayUrl"))})
            self._lojas = lojas
        return self._lojas

    def dominios_lojas(self) -> list[str]:
        """Sites das lojas aprovadas (onde o link de afiliado pode terminar)."""
        vistos: list[str] = []
        for loja in self.lojas():
            d = loja.get("dominio")
            if d and d not in vistos:
                vistos.append(d)
        return vistos[:MAX_LOJAS]

    # ------------------------------------------------------------ produtos (Create-a-Feed)
    def _baixar(self, url: str) -> bytes | None:
        resp = self.http.get(url, stream=True)
        partes, total = [], 0
        for bloco in resp.iter_content(65536):
            total += len(bloco)
            if total > MAX_FEED_BYTES:
                resp.close()
                return None
            partes.append(bloco)
        resp.close()
        return b"".join(partes)

    def url_lista_feeds(self) -> str:
        """Endereço da lista de feeds: a chave sozinha (formato atual) ou o link inteiro copiado da Awin."""
        c = self.chave_feed.strip()
        if c.startswith("https://"):
            novo = re.fullmatch(r"https://ui\.awin\.com/productdata-darwin-download/publisher/(\d+)/([A-Za-z0-9]+)/1/feedList/?", c)
            antigo = re.fullmatch(r"https://productdata\.awin\.com/datafeed/list/apikey/([A-Za-z0-9]+)/?", c)
            if novo and novo.group(1) != self.publisher_id:
                raise ErroIntegracao("Awin: o link do feed é de outra conta (ID de afiliado diferente)", servico="awin")
            if not (novo or antigo):
                raise ErroIntegracao("Awin: link do feed não reconhecido; cole o de \"Download da Lista de Feed\"", servico="awin")
            return c
        if not re.fullmatch(r"[A-Za-z0-9]{16,64}", c):
            raise ErroIntegracao("Awin: chave do feed inválida", servico="awin")
        return f"{FEEDS_NOVO}/{self.publisher_id}/{c}/1/feedList"

    def feeds(self) -> list[dict]:
        """Feeds das lojas aprovadas, em português/Brasil, com o endereço de download."""
        if not self.chave_feed:
            return []
        dados = self._baixar(self.url_lista_feeds())
        if dados is None:
            raise ErroIntegracao("Awin: lista de feeds grande demais", servico="awin")
        saida = []
        for f in ler_csv(dados):
            membro = f.get("membership status", "").lower()
            regiao = f.get("primary region", "").upper()
            url = f.get("url", "")
            if membro not in ("active", "joined") or (regiao and regiao != "BR"):
                continue
            if not url.startswith(ORIGENS_FEED):
                continue   # só baixa do servidor oficial de feeds
            qtd = _num(f.get("no of products"))
            if qtd is not None and qtd > MAX_PRODUTOS_FEED:
                continue
            saida.append({"loja_id": f.get("advertiser id", ""), "loja": f.get("advertiser name", ""), "url": url,
                          "produtos": qtd})
        return saida

    def catalogo(self) -> list[dict]:
        """Linhas de todos os feeds aprovados (baixados 1x por rodada)."""
        if self._catalogo is None:
            linhas: list[dict] = []
            for f in self.feeds():
                try:
                    dados = self._baixar(f["url"])
                except ErroIntegracao:
                    dados = None
                if dados is None:
                    self._feeds_incompletos = True   # feed grande demais ou fora do ar: ninguém dele vira "esgotado"
                    continue
                for l in ler_csv(dados):
                    l.setdefault("merchant_name", f["loja"])
                    l.setdefault("merchant_id", f["loja_id"])
                    l["_busca"] = _normalizar(l.get("product_name") or l.get("title") or "")
                    linhas.append(l)
            self._catalogo = linhas
        return self._catalogo

    def _oferta(self, l: dict) -> OfertaEncontrada | None:
        """Linha do feed → oferta. Aceita o formato clássico da Awin (aw_*) e o novo, baseado no Google
        (id, title, link, price "59.90 BRL", sale_price, availability)."""
        google = "aw_product_id" not in l and ("title" in l or "price" in l)
        if google:
            cheio, promo = _num(l.get("price")), _num(l.get("sale_price"))
            preco = promo if promo and (not cheio or promo < cheio) else cheio
            referencia = cheio if promo and cheio and cheio > promo else None
            texto_preco = f"{l.get('sale_price') or ''} {l.get('price') or ''}".upper()
            moeda = "BRL" if "BRL" in texto_preco or not re.search(r"[A-Z]{3}", texto_preco) else "outra"
            pid = l.get("aw_product_id") or l.get("id") or ""
            titulo = l.get("title") or ""
            pagina = l.get("link") or ""
            disponivel = (l.get("availability") or "in stock").strip().lower() not in ("out of stock", "out_of_stock", "0")
            imagem = l.get("image_link") or ""
            gtin, marca = l.get("gtin") or None, l.get("brand") or None
        else:
            preco = _num(l.get("search_price")) or _num(l.get("store_price"))
            referencia = _num(l.get("rrp_price"))
            moeda = (l.get("currency") or "BRL").upper()
            pid = l.get("aw_product_id") or ""
            titulo = l.get("product_name") or ""
            pagina = l.get("merchant_deep_link") or ""
            disponivel = (l.get("in_stock") or "").strip().lower() not in ("0", "no", "false", "n")
            imagem = l.get("merchant_image_url") or l.get("aw_image_url") or ""
            gtin, marca = l.get("ean") or None, l.get("brand_name") or None
        link = l.get("aw_deep_link") or ""
        if not link.startswith(("https://www.awin1.com/", "https://awin1.com/")):
            # sem link da rede no feed: monta o link de afiliado padrão da Awin com o SEU ID para a página da loja
            mid = str(l.get("merchant_id") or "")
            link = (f"https://www.awin1.com/cread.php?awinmid={mid}&awinaffid={self.publisher_id}&ued={quote(pagina, safe='')}"
                    if mid.isdigit() and pagina.startswith("https://") else "")
        if not preco or preco <= 0 or not link or not pid or moeda != "BRL":
            return None
        original = referencia if referencia and referencia > preco else None
        return OfertaEncontrada(
            marketplace="awin", id_externo=str(pid)[:100], titulo=str(titulo)[:300],
            preco=round(preco, 2), preco_original=original, link_afiliado=link,
            referencia_derivada=original is not None,   # preço do feed: não é preço visto pelo bot na loja
            imagem_url=imagem if imagem.startswith("https://") else None,
            url_produto=pagina or None, disponivel=disponivel,
            vendedor_id=str(l.get("merchant_id") or "") or None,
            vendedor_nome=str(l.get("merchant_name") or "")[:120] or None,
            loja_oficial=None,   # a Awin não informa: nunca presumido
            gtin=gtin, marca=marca)

    def consultar(self, id_externo):
        """Situação do produto no feed de hoje. None (indisponível) SÓ quando todos os feeds foram lidos e o produto
        sumiu; com feed faltando ou vazio, levanta erro e o monitor não mexe na oferta."""
        if not self.chave_feed:
            raise ErroIntegracao("Awin: sem chave do feed não dá para conferir preço", servico="awin")
        if self._indice is None:
            self._indice = {}
            for l in self.catalogo():
                pid = str(l.get("aw_product_id") or l.get("id") or "")
                if pid:
                    self._indice.setdefault(pid[:100], l)
        if not self._indice:
            raise ErroIntegracao("Awin: o feed veio vazio; confiro na próxima rodada", servico="awin")
        linha = self._indice.get(str(id_externo))
        if linha is None:
            if self._feeds_incompletos:
                raise ErroIntegracao("Awin: um dos feeds não foi lido; não dá para afirmar que o produto saiu",
                                     servico="awin")
            return None
        return self._oferta(linha)

    def buscar(self, palavra, limite=30):
        if not self.chave_feed:
            return []
        termos = _normalizar(palavra).split()
        if not termos:
            return []
        achados = [o for o in (self._oferta(l) for l in self.catalogo()
                               if all(t in l["_busca"].split() for t in termos)) if o]
        achados.sort(key=lambda o: o.desconto_pct, reverse=True)
        return achados[: int(limite)]

    # ------------------------------------------------------------ links
    def gerar_link_afiliado(self, url):
        """Link de afiliado (Link Builder) para uma página de uma loja em que você foi aprovada."""
        destino = _dominio(url)
        loja = next((l for l in self.lojas() if l.get("dominio") and destino
                     and (destino == l["dominio"] or destino.endswith("." + l["dominio"]))), None)
        if not loja:
            return None
        r = self._post(f"/publishers/{self.publisher_id}/linkbuilder/generate",
                       {"advertiserId": int(loja["id"]), "destinationUrl": url, "shorten": False})
        link = (r or {}).get("url") or ""
        return link if link.startswith("https://") else None

    # ------------------------------------------------------------ cupons e promoções
    def campanhas(self, limite=20):
        """Offers API: promoções e cupons das lojas aprovadas (Brasil), vigentes."""
        r = self._post(f"/publisher/{self.publisher_id}/promotions", {
            "filters": {"membership": "joined", "regionCodes": ["BR"], "status": "active", "type": "all"},
            "pagination": {"page": 1, "pageSize": max(10, min(int(limite) * 3, 200))}})
        agora = datetime.fromtimestamp(self.relogio(), tz=timezone.utc)
        saida = []
        for p in (r or {}).get("data") or []:
            c = campanha_awin(p, agora)
            if c:
                saida.append(c)
            if len(saida) >= limite:
                break
        return saida

    # ------------------------------------------------------------ comissões
    def comissoes(self, inicio, fim):
        itens, ini = [], inicio
        while ini < fim:
            fim_bloco = min(fim, ini + timedelta(days=DIAS_POR_CHAMADA) - timedelta(seconds=1))
            dados = self._get(f"/publishers/{self.publisher_id}/transactions/",
                              startDate=ini.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
                              endDate=fim_bloco.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
                              timezone="UTC")
            for t in dados if isinstance(dados, list) else []:
                item = item_comissao(t)
                if item:
                    itens.append(item)
            ini = fim_bloco + timedelta(seconds=1)
        return itens

    def testar(self):
        contas = self._get("/accounts")
        lista = (contas or {}).get("accounts") if isinstance(contas, dict) else contas
        ids = {str(a.get("accountId")) for a in lista or [] if isinstance(a, dict)}
        if self.publisher_id not in ids:
            raise ErroIntegracao("o token respondeu, mas não dá acesso a este AWIN_PUBLISHER_ID", servico="awin")
        lojas = self.lojas()
        nomes = ", ".join(l["nome"] for l in lojas[:8]) or "nenhuma ainda"
        if self.chave_feed:
            feeds = self.feeds()
            feed = f"chave do feed OK ({len(feeds)} feed(s) de lojas aprovadas no Brasil)"
            if feeds:   # amostra: baixa o menor feed e confere quantas linhas viram oferta válida (só leitura)
                menor = min(feeds, key=lambda x: x["produtos"] if x["produtos"] is not None else float("inf"))
                dados = self._baixar(menor["url"])
                if dados is None:
                    feed += f"; amostra {menor['loja']}: feed grande demais"
                else:
                    linhas = ler_csv(dados)
                    for l in linhas:
                        l.setdefault("merchant_name", menor["loja"])
                        l.setdefault("merchant_id", menor["loja_id"])
                    validas = [o for o in (self._oferta(l) for l in linhas) if o]
                    colunas = ",".join(sorted(linhas[0])[:12]) if linhas else "-"
                    feed += (f"; amostra {menor['loja']}: {len(validas)} de {len(linhas)} produto(s) lidos com preço "
                             f"e link (colunas: {colunas})")
        else:
            feed = "SEM chave de feed (só cupons e comissões)"
        return f"awin: REAL ✔ conta {self.publisher_id} acessível; {len(lojas)} loja(s) aprovada(s): {nomes}; {feed}"


def campanha_awin(p: dict, agora: datetime) -> CampanhaEncontrada | None:
    """Promoção/cupom da Offers API → campanha. Só com link de rastreio da Awin e dentro da validade."""
    link = p.get("urlTracking") or ""
    fim = _data(p.get("endDate"))
    if not p.get("promotionId") or not link.startswith("https://") or not fim or fim <= agora:
        return None
    loja = ((p.get("advertiser") or {}).get("name") or "").strip()
    if (p.get("advertiser") or {}).get("joined") is False:
        return None
    titulo = (p.get("title") or "").strip()
    codigo = ((p.get("voucher") or {}).get("code") or "").strip()
    if codigo:
        titulo = f"{titulo} · cupom {codigo}"
    if loja and not titulo.lower().startswith(loja.lower()):
        titulo = f"{loja}: {titulo}"
    titulo = titulo[:120]
    if len(titulo) < 3:
        return None
    inicio = _data(p.get("startDate"))
    return CampanhaEncontrada(marketplace="awin", id_externo=f"awin-{p['promotionId']}"[:100], titulo=titulo,
                              link_afiliado=link, fim_em=fim, inicio_em=inicio if inicio and inicio < fim else None)


STATUS = {"pending": "pendente", "approved": "confirmada", "declined": "cancelada", "deleted": "cancelada"}


def item_comissao(t: dict) -> dict | None:
    if not t.get("id"):
        return None
    valor = _num((t.get("commissionAmount") or {}).get("amount"))
    venda = _num((t.get("saleAmount") or {}).get("amount"))
    moeda = ((t.get("commissionAmount") or {}).get("currency") or "BRL").upper()
    if valor is None or moeda != "BRL":
        return None
    quando = _data(t.get("transactionDate")) or datetime.now(timezone.utc)
    loja = t.get("advertiserName") or t.get("advertiserId") or ""
    return {"referencia_externa": f"awin-{t['id']}", "id_externo": str(t.get("advertiserId") or ""),
            "descricao": f"Awin · {loja}"[:300], "valor_venda": venda, "valor_comissao": valor,
            "data_venda": quando.astimezone(timezone(timedelta(hours=-3))).strftime("%Y-%m-%d"),
            "status": STATUS.get(str(t.get("commissionStatus") or "").lower(), "pendente")}
