# Veri Kaynakları

İlke: Türkiye'deki resmi kaynak varsa o kullanılır. Yabancı servisler yalnızca
yerel karşılığı olmayan veride ya da yerel kaynak çöktüğünde devreye girer.

| Veri | Asıl kaynak | Yedek / tamamlayıcı |
| --- | --- | --- |
| Anlık durum | MGM `sondurumlar` | Open-Meteo |
| Günlük ve saatlik tahmin | MGM `tahminler` | - |
| Uyarılar | MGM MeteoUyarı `meteoalarm` | - |
| İl, ilçe, koordinat | MGM `merkezler`, `meteoalarm/towns` | Open-Meteo geocoding (yalnızca mahalle/semt) |
| Türkiye geneli uç değerler, yağış, kar | MGM `sondurumlar/*` | - |
| Deniz suyu sıcaklığı | MGM Piri Reis | Open-Meteo |
| Dalga | Open-Meteo | - |
| Hava kalitesi | İBB (yalnızca İstanbul, PM10 ve NO2) | Open-Meteo |
| UV, polen | Open-Meteo | - |
| Gün doğumu/batımı, ay evresi | Yerel hesap | - |
| İl sınırları | GitHub `alpers/Turkey-Maps-GeoJSON` | - |
