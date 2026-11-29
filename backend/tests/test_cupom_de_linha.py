"""Cupom vindo do banco (REST devolve datas como texto): a rodada real quebrava com NameError."""
from datetime import timezone

from app.modelos import Cupom


def test_cupom_de_linha_com_data_em_texto():
    c = Cupom.de_linha({"id": 1, "marketplace_codigo": "awin", "titulo": "Nike: 20%", "fim_em": "2026-12-05T23:59:59Z"})
    assert c.fim_em.year == 2026 and c.fim_em.tzinfo == timezone.utc
