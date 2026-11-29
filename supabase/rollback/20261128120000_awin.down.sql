-- Reverte a 030 (Awin) e volta ao esquema da 029.
-- Só remove o marketplace se nada ainda depender dele (produtos ou cupons da Awin já gravados).
delete from public.marketplaces m where m.codigo = 'awin'
  and not exists (select 1 from public.produtos p where p.marketplace_id = m.id)
  and not exists (select 1 from public.cupons c where c.marketplace_id = m.id);
alter table public.marketplaces drop column if exists atribuicao_no_caminho;
delete from public.configuracoes where chave = 'recursos.fonte_awin';
