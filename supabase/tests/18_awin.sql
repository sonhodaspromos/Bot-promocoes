-- Testes · Awin (migration 030)
create or replace function testes.t_awin()
returns table (teste text, ok boolean, detalhe text)
language plpgsql set search_path = pg_catalog as $$
declare m record; cat int; prod bigint; s text;
begin
  teste := 'marketplace awin nasce desativado, com domínios da rede, padrão de link e atribuição no caminho';
  select * into m from public.marketplaces where codigo = 'awin';
  ok := m.modo = 'desativado' and m.dominios_afiliado = array['awin1.com', 'tidd.ly'] and m.possui_api
        and m.parametros_afiliado = array['awinaffid', 'a'] and m.atribuicao_no_caminho
        and m.dominios_destino = '{}' and m.id_afiliado is null
        and (select count(*) from public.marketplaces where atribuicao_no_caminho) = 1;
  detalhe := format('modo=%s', m.modo);
  return next;

  teste := 'flag recursos.fonte_awin desligada por padrão';
  ok := (select valor = 'false'::jsonb and tipo = 'booleano' from public.configuracoes where chave = 'recursos.fonte_awin');
  detalhe := null;
  return next;

  teste := 'link da Awin aceito; link comum da loja e domínio disfarçado recusados pelo banco';
  begin
    insert into public.categorias (nome, slug) values ('Cat Awin', 'cat-awin') returning id into cat;
    insert into public.produtos (marketplace_id, id_externo, categoria_id, titulo, preco_atual)
      values (m.id, 'AW-1', cat, 'Blusa de teste', 79.90) returning id into prod;
    insert into public.links_afiliados (produto_id, url, validado)
      values (prod, 'https://www.awin1.com/cread.php?awinmid=17713&awinaffid=123456&ued=https%3A%2F%2Fwww.lojasrenner.com.br%2Fp%2F1', true);
    insert into public.links_afiliados (produto_id, url, validado) values (prod, 'https://tidd.ly/3AbC9xY', true);
    -- link de produto do feed (pclick.php) também é aceito (032)
    insert into public.links_afiliados (produto_id, url, validado)
      values (prod, 'https://www.awin1.com/pclick.php?p=40643112345&a=1046019&m=17713', true);
    s := testes.erro_de(format($q$insert into public.links_afiliados (produto_id, url, validado) values (%s, 'https://www.lojasrenner.com.br/p/1', true)$q$, prod));
    ok := s is not null;
    s := testes.erro_de(format($q$insert into public.links_afiliados (produto_id, url, validado) values (%s, 'https://www.awin1.com.golpe.com/cread.php?x=1', true)$q$, prod));
    ok := ok and s is not null;
    s := testes.erro_de(format($q$insert into public.links_afiliados (produto_id, url, validado) values (%s, 'https://www.awin1.com/outra-pagina', true)$q$, prod));
    ok := ok and s is not null
          and (select count(*) from public.links_afiliados where produto_id = prod and validado) = 3;
    -- campanha/cupom da Offers API (link de rastreio da Awin) é aceita
    insert into public.cupons (marketplace_id, tipo, origem, id_externo, titulo, link_afiliado, fim_em)
      values (m.id, 'campanha', 'automatica', 'awin-1', 'Renner: 20% off', 'https://www.awin1.com/cread.php?awinmid=17713&awinaffid=123456', now() + interval '3 days');
    ok := ok and exists (select 1 from public.cupons where id_externo = 'awin-1');
    detalhe := s;
    raise exception using errcode = 'TT000';
  exception when sqlstate 'TT000' then null; when others then ok := false; detalhe := sqlerrm; end;
  return next;
end $$;
