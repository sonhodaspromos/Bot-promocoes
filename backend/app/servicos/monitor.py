"""Monitor das ofertas publicadas: preço, disponibilidade e link.

Quando a loja tem API (Shopee), consulta preço e estoque; o banco pausa a oferta sozinho se o
preço subir além da tolerância ou o produto esgotar. Sem API (Mercado Livre), lê a página pública do
produto a cada 6 h (monitor.intervalo_pagina_horas) e atualiza preço/estoque do mesmo jeito; se a
página não deixar ler o preço, ao menos confere se o link abre. Link quebrado é invalidado e o banco pausa.
"""
from __future__ import annotations

from ..cliente_http import ClienteHTTP
from ..erros import ErroBanco, ErroIntegracao
from ..integracoes.base import FonteOfertas
from ..logs import Log
from ..repositorio import Repositorio
from datetime import datetime, timedelta, timezone

from .comum import ajuste, num
from .pagina_produto import ler_pagina
from .inteligencia import normalizar_titulo

VARIACAO_MAXIMA = (0.4, 1.8)   # preço lido abaixo de 40% ou acima de 180% do atual: não aplica sozinho


def leitura_suspeita(it: dict, d: dict) -> str | None:
    """A página lida é mesmo a do produto, e o preço é plausível? Na 1ª rodada real, páginas diferentes do Mercado
    Livre voltaram todas com R$ 3.739 (outro produto). Sem confirmar o produto, o preço NÃO é aplicado."""
    salvo = [t for t in normalizar_titulo(it.get("titulo") or "").split() if len(t) >= 3]
    lido = set(normalizar_titulo(d.get("titulo") or "").split())
    if not d.get("titulo"):
        return "a página não mostrou o nome do produto"
    if salvo and sum(t in lido for t in salvo) / len(salvo) < 0.5:
        return f"a página parece ser de outro produto ({str(d['titulo'])[:60]})"
    atual = float(it.get("preco_promocional") or 0)
    if atual > 0 and not (VARIACAO_MAXIMA[0] <= d["preco"] / atual <= VARIACAO_MAXIMA[1]):
        return f"variação grande demais (R$ {atual:.2f} → R$ {d['preco']:.2f}); confira à mão e use 🔁 Republicar"
    return None
from .validacao import LinkTemporariamenteIndisponivel, validar_link

LER_PAGINA = {"mercado_livre"}  # lojas sem API cuja página pública traz o preço


def _recente(quando, horas: float, agora: datetime) -> bool:
    if not quando:
        return False
    if isinstance(quando, str):
        try:
            quando = datetime.fromisoformat(quando.replace("Z", "+00:00"))
        except ValueError:
            return False
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=timezone.utc)
    return agora - quando < timedelta(hours=horas)


class ServicoMonitor:
    def __init__(self, repo: Repositorio, fontes: dict[str, FonteOfertas], log: Log, http: ClienteHTTP | None = None,
                 resolver=None, relogio=None):
        self.repo, self.fontes, self.log = repo, fontes, log
        self.http = http or ClienteHTTP("monitor", tentativas=2)
        self.resolver = resolver
        self.relogio = relogio or (lambda: datetime.now(timezone.utc))

    def executar(self, cfg: dict, limite: int | None = None) -> int:
        if not ajuste(cfg, "monitor.ativo"):
            return 0
        if limite is None:  # quantas ofertas por rodada (publicadas + fila, cada grupo)
            try:
                limite = max(1, min(200, int(cfg.get("monitor.max_por_rodada") or 30)))
            except (TypeError, ValueError):
                limite = 30
        self._pagina_bloqueada = None  # a loja pediu verificação de robô: para de ler páginas nesta rodada
        verificadas = 0
        for it in self.repo.publicadas_para_monitorar(int(num(cfg, "monitor.acompanhar_dias")), limite):
            fonte = self.fontes.get(it["marketplace"])
            try:
                if fonte and fonte.suporta_consulta:
                    atual = fonte.consultar(it["id_externo"])
                    if atual is None:
                        self.repo.atualizar_produto(it["produto_id"], it["preco_promocional"], False, None)
                        self.log.info("monitor", "Produto indisponível: oferta será pausada", promocao_id=it["promocao_id"])
                    else:
                        self.repo.atualizar_produto(it["produto_id"], atual.preco, atual.disponivel, atual.preco_original)
                elif (it.get("link_url") and it["marketplace"] in LER_PAGINA and cfg.get("monitor.ler_preco_pagina", True)
                      and self._conferir_pagina(it, cfg)):
                    pass
                elif it.get("link_url") and ajuste(cfg, "monitor.verificar_links"):
                    r = validar_link(it["link_url"], it["dominios"], self.http, resolver=self.resolver,
                                     demo=it["marketplace"] == "demo", verificar_http=True,
                                     dominios_destino=it.get("dominios_destino") or None)
                    if not r.valido:
                        self.repo.invalidar_link(it["link_id"], r.motivo or "link inválido")
                        self.log.info("monitor", f"Link invalidado: {r.motivo}", promocao_id=it["promocao_id"])
                verificadas += 1
            except LinkTemporariamenteIndisponivel as e:
                self.log.aviso("monitor", "Loja fora do ar agora; confiro depois", erro=str(e))
            except (ErroIntegracao, ErroBanco) as e:
                self.log.erro("monitor", "Falha ao conferir oferta", promocao_id=it["promocao_id"], erro=str(e))
        if cfg.get("monitor.conferir_fila", True) and cfg.get("monitor.ler_preco_pagina", True):
            verificadas += self._conferir_fila(cfg, limite)
        return verificadas

    def _conferir_fila(self, cfg: dict, limite: int) -> int:
        """Ofertas na FILA (ainda não publicadas) de lojas sem API: lê a página a cada monitor.intervalo_pagina_horas.
        Preço subiu além da tolerância ou esgotou → o banco pausa; senão a oferta passa a ter o preço de agora
        (nada foi divulgado com o preço antigo). Assim o post nunca sai com preço velho."""
        horas = float(cfg.get("monitor.intervalo_pagina_horas") or 1)
        feitas = 0
        try:
            itens = self.repo.aprovadas_para_conferir(limite)
        except (ErroBanco, NotImplementedError):
            return 0
        for it in itens:
            if getattr(self, "_pagina_bloqueada", None):
                break
            fonte = self.fontes.get(it["marketplace"])
            if it["marketplace"] not in LER_PAGINA and not (fonte and fonte.suporta_consulta):
                continue
            if _recente(it.get("verificado_em"), horas, self.relogio()):
                continue
            if it["marketplace"] not in LER_PAGINA:   # loja com API/feed (ex.: Awin): consulta oficial, sem ler página
                try:
                    atual = fonte.consultar(it["id_externo"])
                    if atual is None:
                        self.repo.atualizar_produto(it["produto_id"], float(it["preco_promocional"]), False, None)
                        self.log.info("monitor", "Fila: produto saiu do catálogo da loja; oferta será pausada",
                                      promocao_id=it["promocao_id"])
                    else:
                        self.repo.atualizar_produto(it["produto_id"], atual.preco, atual.disponivel, atual.preco_original)
                        self.repo.sincronizar_oferta_na_fila(it["promocao_id"], atual.preco, None, False)
                    feitas += 1
                except (ErroIntegracao, ErroBanco) as e:
                    self.log.aviso("monitor", "Fila: não deu para conferir na API da loja", promocao_id=it["promocao_id"],
                                   erro=str(e))
                continue
            if not it.get("link_url"):
                continue
            try:
                dominios = list(it.get("dominios") or []) + list(it.get("dominios_destino") or [])
                d = ler_pagina(self.http, it["link_url"], dominios, resolver=self.resolver)
                self._anotar_bloqueio(d)
                if d.get("quebrado"):
                    if it.get("link_id"):
                        self.repo.invalidar_link(it["link_id"], d["erro"])
                    self.log.info("monitor", f"Fila: link invalidado ({d['erro']})", promocao_id=it["promocao_id"])
                elif not d.get("preco"):
                    self.log.aviso("monitor", f"Fila: não deu para ler o preço da página ({d.get('erro')})",
                                   promocao_id=it["promocao_id"])
                    continue
                elif suspeita := leitura_suspeita(it, d):
                    self.log.aviso("monitor", f"Fila: preço NÃO atualizado: {suspeita}", promocao_id=it["promocao_id"])
                    continue
                else:
                    self.repo.atualizar_produto(it["produto_id"], d["preco"], d["disponivel"], d.get("preco_antigo"))
                    self.repo.sincronizar_oferta_na_fila(it["promocao_id"], d["preco"], d.get("preco_antigo"),
                                                         d.get("preco_pix", False))
                    if abs(d["preco"] - float(it["preco_promocional"])) >= 0.01:
                        self.log.info("monitor", f"Fila: preço atualizado de R$ {float(it['preco_promocional']):.2f} "
                                                 f"para R$ {d['preco']:.2f}", promocao_id=it["promocao_id"])
                feitas += 1
            except LinkTemporariamenteIndisponivel as e:
                self.log.aviso("monitor", "Loja fora do ar agora; confiro depois", erro=str(e))
            except (ErroIntegracao, ErroBanco) as e:
                self.log.erro("monitor", "Falha ao conferir oferta da fila", promocao_id=it["promocao_id"], erro=str(e))
        return feitas

    def _conferir_pagina(self, it: dict, cfg: dict) -> bool:
        """True = resolvido pela leitura da página (atualizou o preço ou invalidou o link).
        False = ainda não é hora (conferida há menos de monitor.intervalo_pagina_horas) ou não deu para ler o
        preço: segue a conferência simples do link, como antes."""
        horas = float(cfg.get("monitor.intervalo_pagina_horas") or 1)
        if _recente(it.get("verificado_em"), horas, self.relogio()) or getattr(self, "_pagina_bloqueada", None):
            return False
        dominios = list(it.get("dominios") or []) + list(it.get("dominios_destino") or [])
        d = ler_pagina(self.http, it["link_url"], dominios, resolver=self.resolver)
        self._anotar_bloqueio(d)
        if d.get("quebrado"):
            self.repo.invalidar_link(it["link_id"], d["erro"])
            self.log.info("monitor", f"Link invalidado: {d['erro']}", promocao_id=it["promocao_id"])
            return True
        if not d.get("preco"):
            self.log.aviso("monitor", f"Não deu para ler o preço da página: {d.get('erro')}", promocao_id=it["promocao_id"])
            return False
        if suspeita := leitura_suspeita(it, d):
            self.log.aviso("monitor", f"Preço NÃO atualizado: {suspeita}", promocao_id=it["promocao_id"])
            return False
        self.repo.atualizar_produto(it["produto_id"], d["preco"], d["disponivel"], d.get("preco_antigo"))
        self.log.info("monitor", f"Preço conferido na página: R$ {d['preco']:.2f}", promocao_id=it["promocao_id"])
        return True

    def _anotar_bloqueio(self, d: dict) -> None:
        """Loja pediu verificação de robô: não insiste nesta rodada (evita piorar o bloqueio); tenta na próxima."""
        if "robô" in str(d.get("erro") or "") and not getattr(self, "_pagina_bloqueada", None):
            self._pagina_bloqueada = d["erro"]
            self.log.aviso("monitor", "A loja pediu verificação de robô: leitura de páginas pausada até a próxima rodada")
