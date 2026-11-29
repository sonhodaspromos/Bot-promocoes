# Awin no Bot de Ofertas

Status: **implementado e testado só com dados simulados.** Não está aprovado com a conta real. A aprovação
vem só depois do `validar-integracoes` passar com o seu ID e o seu token.

## O que a integração faz

| Parte | API oficial da Awin | Para onde vai no bot |
|---|---|---|
| Lojas aprovadas | `GET /publishers/{id}/programmes?relationship=joined` | Sites das lojas viram os destinos permitidos dos links; o seu ID vira o identificador exigido |
| Produtos com foto e preço | Create-a-Feed (`productdata.awin.com`, chave própria) | Busca pelas palavras-chave das categorias → ofertas |
| Cupons e promoções | Offers API `POST /publisher/{id}/promotions` (só leitura) | Aba Cupons (campanhas automáticas, com o código no título) |
| Link de afiliado | Link Builder `POST /publishers/{id}/linkbuilder/generate` | Quando um link precisa ser convertido |
| Comissões | `GET /publishers/{id}/transactions/` (até 31 dias por chamada) | Financeiro (pendente / confirmada / cancelada) |
| Teste da credencial | `GET /accounts` | `validar-integracoes` |

Detalhes do comportamento:

- **Nome da loja na arte e no texto:** todas as lojas da Awin ficam no marketplace `awin`, mas a arte e a legenda mostram a loja do produto (Renner, Casas Bahia...), não "Awin".
- **"Preço de":** o `rrp_price` do feed é o preço sugerido, não um preço visto na loja. Ele entra como referência derivada, e o motor não o trata como desconto comprovado.
- **Moeda:** produtos e comissões que não estão em reais são ignorados. O bot não converte valores nem os inventa.
- **Feed:**
  - só entram lojas aprovadas, com região Brasil e download vindo do servidor oficial;
  - feeds com mais de 40 MB ou 300 mil produtos são pulados;
  - o feed é baixado uma vez por rodada.
- **Cupons:**
  - a Awin reúne várias lojas, então o bot **não sugere** produtos para cupons da Awin;
  - isso evita, por exemplo, sugerir um cupom da Renner num produto de outra loja.
- **Atribuição (prova da comissão):**
  - o seu ID vai no link da rede (`awin1.com/cread.php?awinaffid=…`);
  - a coluna `marketplaces.atribuicao_no_caminho` faz o validador procurar o parâmetro só nos endereços da própria Awin;
  - o link ainda precisa terminar no site de uma loja aprovada;
  - um ID de outra conta é recusado, e o parâmetro num site de terceiro não conta.

## Segurança

- Flag `recursos.fonte_awin` **desligada** por padrão: sem ela o bot nem acessa a Awin para buscar produtos ou cupons.
- O marketplace `awin` nasce `desativado` e só vira `real` com credenciais e com `awin` em `INTEGRACOES_ATIVAS`.
- No `validar-integracoes`, o cliente somente leitura deixa passar a Offers API (só consulta) e bloqueia o Link Builder (cria link).
- O token, o ID e a chave do feed são mascarados nos logs. A chave do feed vai no endereço, e esse endereço nunca é registrado.

## O que a dona precisa fazer (sem mandar nenhuma chave para ninguém)

1. Conta de afiliada aprovada na Awin, e aprovação no programa de cada loja (leia as regras de cada uma: algumas proíbem perfis de ofertas e cupons).
2. No painel da Awin, copiar o **ID de afiliado** (Publisher ID) e criar o **token da API**.
3. Em Ferramentas → Crie um Feed, copiar o link de **"Download da Lista de Feed"** (`ui.awin.com/productdata-darwin-download/publisher/{id}/{chave}/1/feedList`). Pode cadastrar o link inteiro ou só a chave, que é a parte entre o ID e `/1/feedList`. Ela é diferente do token. O bot aceita o formato clássico de feed (aw_*) e o novo, baseado no Google; quando o feed não traz o link da Awin, o bot monta o link padrão (`cread.php`) com o seu ID.
4. No painel do bot, em Ajustes → Credenciais, cadastrar:
   - `Awin · ID de afiliado`;
   - `Awin · token da API`;
   - `Awin · chave do feed` (opcional: sem ela, o bot pega só os cupons e as comissões).
5. Acrescentar `awin` à variável `INTEGRACOES_ATIVAS` do GitHub e rodar o `validar-integracoes`.
6. Só com a validação aprovada: ligar `recursos.fonte_awin` em Ajustes.

## Banco

- Migration `20261128120000_awin.sql` (030):
  - flag `recursos.fonte_awin`;
  - coluna `marketplaces.atribuicao_no_caminho`;
  - marketplace `awin`.
- Reversão: `supabase/rollback/20261128120000_awin.down.sql`. Ela não apaga o marketplace se já houver produtos ou cupons da Awin.
- Testes:
  - banco: `supabase/tests/18_awin.sql`;
  - backend: `backend/tests/test_awin.py`, com 23 testes.
