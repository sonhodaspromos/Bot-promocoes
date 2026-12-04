-- Testes · catálogo/vitrine com ofertas da fila (migration 031)
create or replace function testes.t_catalogo_vitrine()
returns table (teste text, ok boolean, detalhe text)
language plpgsql set search_path = pg_catalog as $$
declare b record; promo bigint; n int;
begin
  teste := 'oferta aprovada, em estoque, link validado e preço conferido entra no catálogo; sem desconto comprovado, sem "De R$"';
  begin
    select * into b from testes.base();
    update public.produtos set verificado_em = now(), preco_atual = 100, disponivel = true, demo = false where id = b.prod;
    insert into public.promocoes (produto_id, preco_promocional, preco_referencia, status)
      values (b.prod, 100, 150, 'aprovada') returning id into promo;
    insert into public.links_afiliados (produto_id, promocao_id, url, validado, status_http)
      values (b.prod, promo, 'https://afiliado.teste.com.br/p/cat', true, 200);
    select count(*) into n from public.ofertas_vitrine(7) v where v.promocao_id = promo and v.preco_referencia is null;
    ok := n = 1;
    -- flag desligada: some
    update public.configuracoes set valor = 'false' where chave = 'vitrine.incluir_fila';
    ok := ok and not exists (select 1 from public.ofertas_vitrine(7) v where v.promocao_id = promo);
    update public.configuracoes set valor = 'true' where chave = 'vitrine.incluir_fila';
    -- preço subiu desde o cadastro: o banco pausa e some
    update public.produtos set preco_atual = 120 where id = b.prod;
    ok := ok and not exists (select 1 from public.ofertas_vitrine(7) v where v.promocao_id = promo);
    -- preço conferido há muito tempo: some
    update public.produtos set preco_atual = 100, verificado_em = now() - interval '3 days' where id = b.prod;
    update public.promocoes set status = 'aprovada', motivo_status = null where id = promo;
    ok := ok and not exists (select 1 from public.ofertas_vitrine(7) v where v.promocao_id = promo);
    -- esgotado: some
    update public.produtos set verificado_em = now(), disponivel = false where id = b.prod;
    ok := ok and not exists (select 1 from public.ofertas_vitrine(7) v where v.promocao_id = promo);
    -- pausada: some
    update public.produtos set disponivel = true where id = b.prod;
    update public.promocoes set status = 'aprovada', motivo_status = null where id = promo;
    ok := ok and exists (select 1 from public.ofertas_vitrine(7) v where v.promocao_id = promo);
    update public.promocoes set status = 'pausada' where id = promo;
    ok := ok and not exists (select 1 from public.ofertas_vitrine(7) v where v.promocao_id = promo);
    detalhe := format('n=%s', n);
    raise exception using errcode = 'TT000';
  exception when sqlstate 'TT000' then null; when others then ok := false; detalhe := sqlerrm; end;
  return next;

  teste := 'catálogo continua fechado para o público (só service_role)';
  ok := not has_function_privilege('anon', 'public.ofertas_vitrine(integer)', 'execute')
        and not has_function_privilege('authenticated', 'public.ofertas_vitrine(integer)', 'execute');
  detalhe := null;
  return next;
end $$;
