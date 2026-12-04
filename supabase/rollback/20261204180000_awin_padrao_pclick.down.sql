-- Reverte a 032 (volta ao padrão da 030, só cread.php)
update public.marketplaces
   set padrao_afiliado = '^https://(www\.awin1\.com/cread\.php\?\S+|tidd\.ly/[A-Za-z0-9]+)',
       parametros_afiliado = array['awinaffid']
 where codigo = 'awin';
