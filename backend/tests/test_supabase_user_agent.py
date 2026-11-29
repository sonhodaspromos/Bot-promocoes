"""Chave secreta do Supabase (sb_secret_) é recusada com User-Agent de navegador: o banco recebe UA de servidor."""
from app.cliente_http import ClienteHTTP
from app.repositorio import SupabaseRepositorio
from dubles import RespostaFalsa, SessaoFalsa


def test_banco_recebe_user_agent_de_servidor_e_lojas_continuam_com_o_de_navegador():
    s = SessaoFalsa().quando("GET", "supabase.co", RespostaFalsa(200, json=[])).quando("GET", "loja", RespostaFalsa(200))
    repo = SupabaseRepositorio("https://x.supabase.co", "sb_secret_teste", ClienteHTTP("supabase", sessao=s, tentativas=1))
    repo.configuracoes()
    ClienteHTTP("pagina", sessao=s, tentativas=1).get("https://loja.example/p")
    ua_banco = s.chamadas[0]["headers"]["User-Agent"]
    assert "mozilla" not in ua_banco.lower() and ua_banco.startswith("BotDeOfertas")
    assert s.chamadas[-1]["headers"]["User-Agent"].startswith("Mozilla/5.0")
