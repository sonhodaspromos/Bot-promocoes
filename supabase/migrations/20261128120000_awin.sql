-- =============================================================================================
-- 030 · Awin (rede de afiliados com várias lojas) — tudo DESLIGADO por padrão
--   1. Flag recursos.fonte_awin (false): busca no feed de produtos e cupons da Offers API só com ela
--      ligada, com credenciais e com o validar-integracoes aprovado com a conta real
--   2. marketplaces.atribuicao_no_caminho: em rede de afiliados o seu ID vai no link da REDE
--      (awin1.com/cread.php?awinaffid=…), não na página final da loja
--   3. Marketplace "awin" (modo desativado). Os sites das lojas aprovadas (dominios_destino) e o seu
--      ID de afiliado (id_afiliado) são preenchidos pelo bot a partir da API oficial
-- =============================================================================================

insert into public.configuracoes (chave, valor, tipo, descricao, minimo, maximo) values
  ('recursos.fonte_awin', 'false', 'booleano',
   'Fonte Awin (rede de afiliados: produtos do feed, cupons e comissões pela API oficial). Exige validação real', null, null)
on conflict (chave) do nothing;

alter table public.marketplaces
  add column atribuicao_no_caminho boolean not null default false;
comment on column public.marketplaces.atribuicao_no_caminho is
  'Rede de afiliados: o parâmetro com o seu ID é conferido nos endereços da própria rede (domínios de afiliado) '
  'durante o redirecionamento, e o link ainda precisa terminar num site de destino da loja.';

insert into public.marketplaces (codigo, nome, site_url, dominios_afiliado, possui_api, modo,
                                 padrao_afiliado, parametros_afiliado, atribuicao_no_caminho) values
  ('awin', 'Awin', 'https://www.awin.com', array['awin1.com', 'tidd.ly'], true, 'desativado',
   '^https://(www\.awin1\.com/cread\.php\?\S+|tidd\.ly/[A-Za-z0-9]+)', array['awinaffid'], true)
on conflict (codigo) do nothing;
