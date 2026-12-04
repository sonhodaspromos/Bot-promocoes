-- =============================================================================================
-- 031 · Catálogo (vitrine) com as ofertas ATIVAS da fila, não só as postadas pelo bot
--   A dona posta os stories à mão; nada fica "publicada" pelo bot. Com vitrine.incluir_fila = true,
--   as ofertas aprovadas também entram, com as mesmas travas de preço:
--     em estoque, link de afiliado validado, preço conferido nas últimas N horas
--     (vitrine.max_horas_sem_conferir) e sem alta desde o cadastro.
--   "De R$" e % continuam só com desconto comprovado.
--   As publicadas seguem a regra antiga (últimos p_dias, classificação boa/excelente).
-- =============================================================================================

insert into public.configuracoes (chave, valor, tipo, descricao, minimo, maximo) values
  ('vitrine.incluir_fila', 'true', 'booleano',
   'Catálogo mostra também as ofertas aprovadas da fila (em estoque, link validado e preço conferido)', null, null)
on conflict (chave) do nothing;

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
         p.imagem_url, p.marca, c.nome,
         -- rede com várias lojas (Awin): mostra a loja do produto (ex.: Nike), não o nome da rede
         case when m.codigo = 'awin' and nullif(p.vendedor_nome, '') is not null then p.vendedor_nome else m.nome end,
         m.codigo, l.id, coalesce(pr.publicada_em, pr.criado_em), p.verificado_em
    from public.promocoes pr
    join public.produtos p on p.id = pr.produto_id and p.disponivel
    join public.marketplaces m on m.id = p.marketplace_id
    left join public.categorias c on c.id = p.categoria_id
    join lateral (select id from public.links_afiliados where produto_id = p.id and ativo and validado
                   order by validado_em desc nulls last limit 1) l on true
   where not pr.demo and not p.demo
     and ((pr.status = 'publicada'
           and pr.publicada_em >= now() - make_interval(days => greatest(p_dias, 1))
           and pr.classificacao in ('excelente', 'boa'))
          or (pr.status = 'aprovada' and privado.config_bool('vitrine.incluir_fila', true)))
     and (pr.fim_em is null or pr.fim_em > now())
     -- preço conferido recentemente e que não subiu desde o cadastro/publicação
     and p.verificado_em >= now() - make_interval(hours => privado.config_numero('vitrine.max_horas_sem_conferir', 24)::int)
     and p.preco_atual is not null and p.preco_atual <= pr.preco_promocional * 1.005
   order by coalesce(pr.publicada_em, pr.criado_em) desc
   limit 500;
$$;
revoke execute on function public.ofertas_vitrine(integer) from public, anon, authenticated;
grant execute on function public.ofertas_vitrine(integer) to service_role;
