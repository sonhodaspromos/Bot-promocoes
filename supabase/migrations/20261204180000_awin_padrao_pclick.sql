-- =============================================================================================
-- 032 · Awin: os links dos FEEDS de produtos são www.awin1.com/pclick.php?p=…&a=<seu ID>&m=<loja>
--   (não cread.php). O padrão da 030 só aceitava cread.php e recusou esses links como "sem atribuição".
-- =============================================================================================
update public.marketplaces
   set padrao_afiliado = '^https://(www\.awin1\.com/(cread|pclick)\.php\?\S+|tidd\.ly/[A-Za-z0-9]+)',
       parametros_afiliado = array['awinaffid', 'a']
 where codigo = 'awin';
