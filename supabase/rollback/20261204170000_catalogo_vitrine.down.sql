-- Reverte a 031: a vitrine volta a mostrar só as ofertas publicadas pelo bot (definição da auditoria_expansao).
delete from public.configuracoes where chave = 'vitrine.incluir_fila';
create or replace function public.ofertas_vitrine(p_dias int default 7)
returns table (promocao_id bigint, titulo text, preco numeric, preco_referencia numeric, desconto_pct numeric,
               desconto_comprovado boolean, imagem_url text, marca text, categoria text, marketplace_nome text,
               marketplace_codigo text, link_id bigint, publicada_em timestamptz, conferido_em timestamptz)
language sql stable security definer set search_path = '' as $$
  select pr.id, p.titulo, pr.preco_promocional,
         case when coalesce((pr.analise ->> 'desconto_comprovado')::boolean, false) then pr.preco_referencia end,
         case when coalesce((pr.analise ->> 'desconto_comprovado')::boolean, false)
              then coalesce((pr.analise ->> 'desconto_real')::numeric, pr.desconto_pct) end,
         coalesce((pr.analise ->> 'desconto_comprovado')::boolean, false),
         p.imagem_url, p.marca, c.nome, m.nome, m.codigo, l.id, pr.publicada_em, p.verificado_em
    from public.promocoes pr
    join public.produtos p on p.id = pr.produto_id and p.disponivel
    join public.marketplaces m on m.id = p.marketplace_id
    left join public.categorias c on c.id = p.categoria_id
    join lateral (select id from public.links_afiliados where produto_id = p.id and ativo and validado
                   order by validado_em desc nulls last limit 1) l on true
   where pr.status = 'publicada' and not pr.demo and not p.demo
     and pr.publicada_em >= now() - make_interval(days => greatest(p_dias, 1))
     and pr.classificacao in ('excelente', 'boa')
     and (pr.fim_em is null or pr.fim_em > now())
     -- preço conferido recentemente e que não subiu desde a publicação
     and p.verificado_em >= now() - make_interval(hours => privado.config_numero('vitrine.max_horas_sem_conferir', 24)::int)
     and p.preco_atual is not null and p.preco_atual <= pr.preco_promocional * 1.005
   order by pr.publicada_em desc
   limit 500;
$$;

revoke execute on function public.ofertas_vitrine(integer) from public, anon, authenticated;
grant execute on function public.ofertas_vitrine(integer) to service_role;
