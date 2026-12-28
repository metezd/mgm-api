# Changelog

Bu proje [Semantik Sürümleme](https://semver.org/lang/tr/) kullanır.
`0.x` sürümlerde API henüz kararlı kabul edilmez, küçük sürümler
(0.1 → 0.2) arasında bile geriye dönük uyumsuz değişiklik olabilir.

## [Yayınlanmadı]

- **Yabancı servis bağımlılığı azaltıldı** (kaynak tablosu: `docs/kaynaklar.md`):
  1. `/konum`: Nominatim yerine MGM'nin koordinat servisi. **Uyumsuz değişiklik:**
     `yontem` artık `mgm-konum` ya da `open-meteo-dogrudan` olur.
  2. Gün doğumu/batımı yerelde hesaplanır; sunrise-sunset.org kaldırıldı.
  3. `/ara`: ilçe adları MGM kataloğunda aranır. 58 ilçe adı benzer bir ile
     gidiyordu (Ümraniye → Osmaniye, Kaş → Kars, İzmit → İzmir). Aynı adlı
     ilçelerde `belirsiz` döner.
  4. Yeni uç nokta: `GET /ilceler/<il>`.
  5. Koordinatlar loglara yazılmaz; Open-Meteo'ya da yuvarlanarak gider.
  6. MGM'nin 4xx yanıtları (403 ve 429 hariç) devre kesiciyi açmaz.
  7. "Hakkâri" gibi şapkalı harfli adlar MGM'ye sadeleştirilmiş gider.

- **MeteoUyarı:** `/uyarilar` artık MGM'nin gerçek uyarı servisini
  (`meteoalarm`) kullanır ve seviye, hadise, açıklama, süre ve ilçeleri düzenli
  alanlarla döner. `?ilce=` eklendi. **Uyumsuz değişiklik:** eski `ham` ve `not`
  alanları kaldırıldı.
  `weather.warning_issued` alarmı yer bazlı çalışır; yeni uyarıda ve seviye
  değişince tetiklenir.

- **MGM tahmin düzeltmeleri:**
  1. **Günler bir gün kayıyordu.** MGM yanıtındaki `Gun1` yarındır, kod bugün
     sayıyordu. Tarihler artık `tarihGunN` alanından okunur, bugünün tahmini
     (`Gun0`) de eklenir: liste bugün + 5 gündür. Bugünün tahmini yayından
     kalktıysa liste yarından başlar.
  2. **Yanlış istasyon numarası.** Günlük ve saatlik tahmin, anlık durumun
     numarasıyla (`merkezId`) soruluyordu. Artık `gunlukTahminIstNo` ve
     `saatlikTahminIstNo` kullanılır; ilçenin saatlik istasyonu yoksa il
     merkezininki alınır.
  3. **`/saatlik` yanıtı düzenlendi:** her öğe bir saattir (`zaman`, `sicaklik`,
     `nem`, `ruzgarHizi`...).
  4. **Eksik ölçümler:** MGM'nin `-9999` değeri artık `null` döner; "altında"
     alarmları bu değer yüzünden tetiklenmez.
  5. `DNM`, `HHY` ve `KYK` durum kodları eklendi.

- **Cache süreleri ayarlandığı kadar geçerli:** Kendi TTL'i olan veriler
  (tahmin 3 saat, il sınırları 30 gün, deniz/Türkiye geneli 30 dk vb.)
  `MGM_CACHE_TTL` + SWR kadar (varsayılan 6 dk) saklandığı için erken
  siliniyordu. Artık her kayıt kendi TTL'i + SWR kadar tutulur.
  1. `guncel_durum`: saat başı ölçüm penceresinden önce alınan kayıt, pencere
     bittikten sonra taze sayılmaz.
  2. `gunluk_tahmin`: cache anahtarı günü içerir; dün alınan yanıt bugünün
     tarihleriyle etiketlenmez.
  3. **Düzeltme:** Tahmin tarihleri sunucu saatine göre değil İstanbul saatine
     göre hesaplanır. UTC'de çalışan Docker imajında 00:00–03:00 arası tarihler
     bir gün geri kalıyordu.

- **İBB hava kalitesi ölçümü cache'leniyor:** Sorgudaki tarih aralığı saniye
  içerdiği ve cache anahtarına girdiği için her istek İBB'ye gidiyordu; anahtar
  artık yalnızca istasyon kimliğini içerir. Aralık sunucu saati yerine İstanbul
  saatiyle hesaplanır.

- **Nominatim cache'i — GPS titremesi ve "adres yok" sonucu:**
  1. Koordinatlar cache anahtarına girmeden önce 3 ondalık basamağa (≈110 m)
     yuvarlanır (`NOMINATIM_KOORDINAT_BASAMAK`); Nominatim'e de yuvarlanmış değer
     sorulur. Eskiden ham float anahtar olduğu için aynı yerde duran bir
     telefonun GPS titremesi her istekte cache ıskalıyordu. Yan etki: üçüncü
     tarafa giden konum ~110 m hassasiyete iner.
  2. **Düzeltme:** Nominatim adres bulamayınca (deniz koordinatı gibi) sonuç hiç
     cache'lenmiyordu: cache yalnızca JSON object/array kabul ettiği için `None`
     yazılırken `MGMWeatherError` fırlıyor, `hava_durumu_konum` bunu yutup Open-Meteo'ya
     düştüğü için sonuç doğru görünüyor ama aynı nokta her seferinde Nominatim'e
     tekrar soruluyordu. Docstring "None döner" diyordu; cache kapalıyken öyleydi,
     açıkken hata fırlatıyordu. Artık her iki durumda `None` döner ve sonuç cache'lenir.
  3. `-0.0` ile `0.0` aynı anahtara düşer. Bağlantı hataları cache'lenmez.

- **Alert eşikleri türe göre doğrulanıyor:** `esik`, sayısal türlerde sonlu
  bir sayı (`temp_threshold`'da zorunlu), `frost_risk`'te bilinen bir don
  seviyesi olmalı; aksi halde kayıt 400 ile reddedilir. `/api/v1/alerts/check`
  her kaydı ayrı işler: bir kaydın hatası diğerlerini durdurmaz, sayısı yanıtta
  `degerlendirilemeyen` alanında döner.

- **Sunucu thread sayısı:** Waitress artık 4 yerine 16 thread ile çalışır
  (`APP_WAITRESS_THREADS`). Yavaş birkaç istek `/health` dahil diğer istekleri
  bekletmez.

- **Kaynak sağlığı — dış servislerin ayrı ayrı izlenmesi:**
  1. `GET /health/kaynaklar`: MGM, Open-Meteo, Nominatim, İBB, sunrise-sunset ve
     Piri Reis için pasif sağlık özeti (`durum`: bilinmiyor | ok | kararsiz | hata,
     son başarı/hata zamanı, ardışık hata, gecikme). Yalnızca gerçek (cache dışı)
     istekleri izler; aktif yoklama yapmaz. Her zaman 200 döner, rate limit ve
     ETag'den muaftır. Hata **mesajı** döndürülmez, yalnızca tür (`http_503`,
     `ConnectTimeout`): mesajlar kullanıcı koordinatı içerebilir.
  2. Prometheus: `mgm_source_requests_total`, `mgm_source_request_duration_seconds`,
     `mgm_source_up`, `mgm_source_last_success_timestamp_seconds` (`kaynak` etiketiyle).
  3. Tek geçiş noktası: loader `MGMWeather._cached_get` içinde bir kez sarılır; 12
     `session.get` noktasının hiçbirine dokunulmadı. Devre açıkken atlanan istekler
     kaynak hatası sayılmaz.
  4. `MGM_KAYNAK_SAGLIK_HATA_ESIGI` (varsayılan 3), `WeatherProvider.kaynak_saglik_ozeti()`.
  5. **Düzeltme:** Piri Reis (`pirireis.mgm.gov.tr`) cache anahtarında `mgm`
     etiketi taşıyordu; artık `piri-reis`. Deploy sonrası Piri Reis verisi bir kez
     yeniden çekilir (kalıcı etkisi yok). Yeni test dosyası: `tests/test_kaynak_saglik.py`.

- **Liste token ömrü:** `manage_token`/`read_token` süresi artık her başarılı
  kullanımda yenilenir; kullanılan bir liste 90. günde erişilemez hale gelmez.
  Yeni oluşturulan bir liste her zaman boş başlar: aynı `liste_id` ile daha önce
  kaydedilmiş favori ve alertler oluşturma sırasında silinir.

- **Loglama (devamı) — request correlation ID + JSON format:**
  1. Her isteğe bir `request_id` atanır (`g.request_id`, `istek_zamanlayici()`
     hook'unda) ve **her log satırına** eklenir (`_RequestIdFiltresi`) —
     eşzamanlı isteklerin log satırları artık birbirine karışmaz.
     Yanıtta `X-Request-ID` header'ı olarak döner. İstemcinin kendi
     `X-Request-ID`'si (ör. bir gateway'in ürettiği izleme ID'si)
     `^[A-Za-z0-9_-]{1,64}$` desenine uyuyorsa kullanılır; uymuyorsa
     (log injection girişimi, aşırı uzun değer) sessizce reddedilip
     sunucu tarafında üretilen bir ID kullanılır. Flask request
     context'i olmayan yerlerde (mgm_client'ın arka plan yenileme
     thread'i gibi) `request_id` `-` görünür.
  2. `LOG_FORMAT=json` ile yapılandırılmış (tek satır JSON) log çıktısı
     eklendi (`_JsonFormatter`) — Render/Datadog gibi log
     toplayıcılarda alan bazlı sorgulama/filtreleme mümkün olur.
     Varsayılan `text` (insan-okur) formatta kalır.
  7 yeni test (`TestRequestId`). 399/399 test geçiyor. Detaylar:
  `docs/development.md`.

- **Proxy arkasında istemci IP'si:** `APP_TRUSTED_PROXY_CIDRS` artık Waitress
  altında da çalışır. Waitress, `X-Forwarded-For`'u uygulamaya ulaşmadan
  sildiği için ayar etkisiz kalıyor ve proxy arkasındaki tüm kullanıcılar aynı
  rate limit kotasını paylaşıyordu. `render.yaml`'a Render ve Cloudflare ağları
  eklendi.

- **Loglama:** İki somut boşluk kapatıldı.
  1. `logging.basicConfig()` artık `app.py`'nin başında çağrılıyor
     (`LOG_LEVEL` env değişkeniyle ayarlanabilir, varsayılan `INFO`).
     Önceden hiçbir yerde çağrılmadığı için `logger.info(...)`
     çağrıları (cache hit/miss, arka plan yenileme, "İstek atılıyor"
     gibi ~28 gözlemlenebilirlik sinyali) Python'ın varsayılan
     davranışı gereği sessizce yutuluyordu — yalnızca warning/error
     görünüyordu. Bu arada iki testte (`TestStaleWhileRevalidate`,
     `TestCircuitBreaker`) zaten var olan, sabit `time.sleep()`'e
     dayanan kırılgan (flaky) senkronizasyon da bulunup deterministik
     polling'e çevrildi (basicConfig'in log yazma maliyeti timing'i
     kaydırınca daha sık tetikleniyordu).
  2. `api/alerts.py`'de webhook hata loglarına artık ham `webhookUrl`
     değil `_webhook_url_maskele()` ile maskelenmiş hali yazılıyor —
     yalnızca scheme+host görünür, path/query tamamen gizlenir (Slack/
     Discord gibi birçok sağlayıcı secret/token'ı path içine gömer,
     sadece query string maskelemek yetersiz kalırdı).
  5 yeni test (`tests/test_alerts_webhook.py`, gerçek log çıktısında
  secret'ın hiç görünmediğini `assertLogs` ile doğruluyor). 392/392
  test geçiyor.

- **Render Blueprint — Redis yalnızca iç ağdan erişilebilir:** `render.yaml`'da
  `ipAllowList` boşaltıldı. Web servisi özel ağ üzerinden bağlandığından
  etkilenmez.

- Ölü kod temizliği: kök dizindeki eski düz dosya `mgm_client.py`
  silindi. `mgm_client/` paketine bölünme çoktan tamamlanmıştı
  (bkz. `2ce3d20` "tek dosyadan cok dosyali pakete bolundu"), Python
  zaten paketi import ediyordu (`import mgm_client` her zaman
  `mgm_client/__init__.py`'yi çözümlüyordu — Python paket/modül aynı
  adı taşıyınca paketi önceliklendirir); düz dosya tamamen gölgede,
  kullanılmayan durumdaydı. `mgm_client/_cli.py`'deki eski
  `python mgm_client.py ...` referansı ve README/development.md'deki
  karşılıkları güncel kullanıma (`python -m mgm_client ...`) çevrildi.
  387/387 test hâlâ geçiyor, davranış değişikliği yok.

- **Tutarsızlık düzeltmesi — `tarih` query param'ı da doğrulanıyor:**
  `/sondurum/en-dusuk-sicakliklar`, `/sondurum/en-yuksek-sicakliklar`,
  `/sondurum/toplam-yagis`'taki `tarih` parametresi daha önce hiç
  doğrulanmadan doğrudan mgm_client'a gidiyordu (il/ilce/arama için
  yapılan sıkı Pydantic doğrulamasıyla tutarsızdı). Yeni
  `TarihSorguModel` (`api/models.py`) hem `YYYY-MM-DD` biçimini hem
  gerçek bir takvim tarihi olduğunu (`date.fromisoformat`) doğruluyor;
  geçersizse 400 döner. 4 yeni test.

- Test coverage artırıldı — `app.py` %63→**%94** (903→888 satır,
  `if __name__ == "__main__":` bloğu `# pragma: no cover` ile hariç
  tutuldu — gerçek sunucu başlatma, entegrasyon testleri kapsamı
  dışında). 94 yeni test: tüm hava verisi route'ları (`/guncel`,
  `/tahmin`, `/saatlik`, `/hava-durumu`, `/hava-kalitesi`,
  `/gun-ay-bilgisi`, `/polen`, `/deniz`, `/map/geojson`,
  `/don-uyarisi`, `/akilli-ozet`, `/sondurum/*`) başarı + hata yolları
  (`FakeMGM`'e bu route'ların çağırdığı ~14 eksik metod eklendi — daha
  önce hiç egzersiz edilmiyorlardı), 4 eksik alert türünün
  (`weather.temp_threshold`, `wind_gust_exceeded`, `frost_risk`,
  `warning_issued`) değerlendirme mantığı, favoriler/alerts CRUD
  route'ları (ekle/sil/listele, max kayıt aşımı, geçersiz liste_id),
  favoriler/alerts'ın Redis-mevcut yazma/okuma/silme dalları + Redis
  hatasında bellek fallback'i (sahte Redis istemcisiyle), cron
  korumalı `/api/v1/alerts/check` (secret yok/yanlış/doğru), iç
  zamanlayıcı (`ENABLE_INTERNAL_SCHEDULER`) kapalı/paket-yok yolları.
  383/383 test geçiyor. **Genel proje coverage'ı %70→%93.**

- Test coverage artırıldı — `api/auth.py` %73→**%100**,
  `api/middleware.py` %74→**%100**. Yeni `tests/test_auth.py` (15
  test: `ListeYetkiService` — liste_id üretimi/doğrulama, Redis+bellek
  depolama ve çakışma tespiti, Bearer token doğrulama, scope karışıklığı
  olmaması, Redis hatasında bellek fallback'i) ve `tests/test_middleware.py`
  (28 test: `RateLimiter` — güvenilir proxy zincirinden gerçek IP
  çözümü, Redis Lua script + bellek fallback, pencere/limit mantığı,
  `validate_json_body`/`validate_date_range`/`route_limit_setting`).
  289/289 test geçiyor, genel proje coverage'ı %80→%82. Sırada:
  `app.py` (%63).

- Test coverage artırıldı (`mgm_client/_kalite_deniz.py` %12→%95,
  `mgm_client/_harita.py` %21→%98, `mgm_client/_don_gun_ay.py`
  %60→%100). 39 yeni test: hava_kalitesi/polen_indeksi/deniz_durumu
  İBB+Piri Reis+Open-Meteo kaynak birleştirme ve fallback yolları,
  harita_geojson'ın 81 il paralel birleştirmesi ve hatada null'a
  düşmesi, don_kiragi_riski eşik sınıflandırması, gün doğumu/batımı ve
  ay evresi hesaplamaları. Genel proje coverage'ı %70→%80. Sırada:
  `app.py` (%63), `api/auth.py`/`api/middleware.py` (%73-74).
  246/246 test geçiyor.

- **Güvenlik — CORS whitelist:** `APP_CORS_ALLOW_ORIGIN`, `"*"`
  (varsayılan, değişmedi) yerine virgülle ayrılmış bir origin
  whitelist'i (`https://a.com,https://b.com`) kabul edecek şekilde
  genişletildi. Whitelist modunda yalnızca eşleşen `Origin` yansıtılır
  (+ `Vary: Origin`), eşleşmeyen/olmayan origin'de CORS header'ı hiç
  eklenmez. 4 yeni test (`TestCorsWhitelist`).

- **Güvenlik — liste_id üretimi:** `POST /favoriler`'da `listeId`
  verilmezse sunucu artık `secrets.token_urlsafe(18)` yerine standart
  bir **UUID v4** üretiyor. Not: erişim kontrolü zaten `listeId`'ye
  değil, ayrıca üretilip yalnızca hash'i saklanan (SHA-256, HMAC-safe
  karşılaştırma) `manage_token`/`read_token`'a dayanıyordu — bu
  değişiklik savunma derinliği amaçlıdır, client'ların kendi
  `listeId`'sini seçebilmesi (geriye dönük uyumluluk için) korundu.
  3 yeni test.

- Redis Pipeline: `_redis_cift_yaz()` eklendi — her başarılı fetch'te
  normal cache + LKG yazımı (ikisi de aktifken) artık iki ayrı Redis
  ağ round-trip'i yerine `redis-py`'nin `pipeline(transaction=False)`
  ile TEK round-trip'te gönderiliyor. `_yukle_singleton` ve
  `_arka_planda_yenile`'nin başarı yollarında (en sık tetiklenen Redis
  trafiği) kullanılıyor; LKG kapalıysa ya da yalnızca biri aktifse
  pipeline'a gerek kalmadan tek `SETEX`'e düşülüyor — davranış aynı,
  sadece ağ gidiş-dönüşü azaltılıyor. 5 yeni test
  (`TestRedisPipelineYazimi`, sahte bir Redis istemcisiyle gerçek
  `pipeline()` çağrı sayısını doğruluyor). 200/200 test geçiyor.
  Detaylar: `docs/resilience.md`.

- Son Bilinen İyi Değer (LKG) katmanı eklendi: normal önbellekten
  (TTL + SWR, varsayılan toplam 6 dakika) tamamen ayrı, çok daha uzun
  ömürlü (`MGM_LKG_TTL_SANIYE`, varsayılan 10800sn = 3 saat — `tahmin_ttl_saniye`
  ile aynı) bir son çare katmanı. Yalnızca hem taze hem bayat dönem
  tükenip gerçek MGM isteği de başarısız olduğunda devreye girer;
  hata fırlatmak yerine son başarılı yanıt sunulur (uygulama uzun
  kesintilerde bile tamamen "çevrimdışı" görünmez). Hem bellek içi
  hem Redis'te (yapılandırılmışsa, konteyner restart'ına dayanıklı
  şekilde) tutulur; `MGM_LKG_AKTIF=0` ile kapatılabilir.
  `mgm_cache_result_total{sonuc="lkg_fallback"}` Prometheus sayacı
  eklendi (mevcut Grafana dashboard'una otomatik yansır). 4 yeni test
  (`TestSonBilinenIyiDeger`). 195/195 test geçiyor, mevcut TTL/SWR/
  circuit-breaker davranışında değişiklik yok. Detaylar:
  `docs/resilience.md`.

- Adapter Pattern: `weather_provider.py` eklendi — soyut `WeatherProvider`
  arayüzü (`abc.ABC`, app.py'nin gerçekten çağırdığı 23 metod) ve bunu
  `MGMWeather` üzerinden sağlayan ince delege katmanı `MGMAdapter`.
  `app.py`'deki global `mgm` artık `WeatherProvider` tipiyle tiplenir
  (`mgm: WeatherProvider = MGMAdapter(_mgm_istemcisi)`); mevcut ~25
  `mgm.xxx(...)` çağrı noktasının hiçbiri değişmedi (MGMAdapter aynı
  isim/imzaları expose ediyor). Amaç: MGM'nin veri kaynağı tamamen
  değişirse ya da ikinci bir sağlayıcı eklenirse tek değişecek yer
  `app.py`'deki tek bir kurulum satırı olsun. 7 yeni test
  (`tests/test_weather_provider.py`, gerçek `MGMWeather` ile uyumluluk
  dahil). 191/191 test geçiyor, davranış değişikliği yok. Detaylar:
  `docs/development.md`.

- `/toplu` ve `/favoriler/<liste_id>` artık her istekte yeni bir
  `ThreadPoolExecutor` açıp kapatmak yerine, uygulama ömrü boyunca
  yaşayan **tek ve sabit boyutlu** paylaşılan bir havuz kullanıyor
  (`APP_TOPLU_MAX_WORKERS`, varsayılan 20). Bu hem thread oluşturma
  overhead'ini azaltır hem de eşzamanlı batch istekleri altında toplam
  thread sayısının sınırsız büyümesini engeller (öngörülebilir kaynak
  tavanı). `requests.Session`'daki HTTP connection pool boyutu da
  (`MGM_HTTP_POOL_MAXSIZE`, varsayılan 20) worker sayısını karşılayacak
  şekilde büyütüldü, aksi halde paralel worker'lar pool seviyesinde
  sıraya girip paralelliğin faydasını azaltıyordu. Not: tam asenkron
  (asyncio/httpx) bir yeniden yazım — `mgm_client`'ın tüm HTTP
  katmanını ve sync public API'sini değiştireceği, 180+ testi
  etkileyeceği için — kapsam dışı bırakıldı; bu, aynı faydayı çok daha
  düşük riskle sağlayan ölçülü bir iyileştirmedir. 2 yeni test.
  Detaylar: `docs/resilience.md`.

- ETag / 304 Not Modified desteği eklendi: başarılı (200), akışsız
  `GET` yanıtlarına `ETag` (Werkzeug `add_etag()`/`make_conditional()`)
  ve `Cache-Control: no-cache` header'ları eklenir; istemci aynı
  `ETag`'i `If-None-Match` ile gönderirse gövde tekrar üretilip
  gönderilmeden `304 Not Modified` döner. `/health` ve `/metrics`
  kapsam dışı. Prometheus metrikleri de 304'ü doğru sayar (hook,
  `metrik_kaydet`'ten önce çalışacak şekilde sıralandı). 8 yeni test
  (`TestEtagConditionalGet`). Detaylar: `docs/resilience.md`.

- Girdi doğrulama/sanitization: `<il>` path parametresi, `ilce`/`il`/`q`
  query parametreleri artık route'a girmeden Pydantic v2 katmanında
  sıkı regex + uzunluk validasyonundan geçiyor (`KonumSorguModel`,
  `SerbestAramaModel`). Yer adları yalnızca harf/boşluk/tire/kesme
  işareti (1-80 karakter), serbest arama harf/rakam/boşluk/virgül/`/`/
  `-`/`.` (1-150 karakter) — XSS/enjeksiyon karakterlerine (`< > " ' ;
  { } | & `` $` vb.) izin verilmiyor, geçersiz girdi 400 ile reddedilir.
  Aynı desenler mevcut POST gövdesi modellerine de uygulandı
  (`AlertGovdeModel.il/ilce`, `FavoriGovdeModel.sorgu`,
  `TopluGovdeModel.sorgular`). 14 yeni test eklendi
  (`TestKonumVeAramaDogrulama`).

- Prometheus + Grafana izleme örneği eklendi: `docker-compose.yml`'e
  `monitoring` profili altında (varsayılan `docker compose up`'ı
  etkilemez) `prometheus` ve `grafana` servisleri eklendi.
  `monitoring/prometheus.yml` `/metrics`'i scrape eder; Grafana veri
  kaynağı ve hazır "mgm-api" dashboard'u (istek hızı, 5xx oranı, p95
  gecikme, cache isabet oranı, circuit breaker durumu, rate-limit
  reddi) `monitoring/grafana/provisioning/` ile otomatik yüklenir.
  Detaylar: `docs/monitoring.md`. Etkinleştirmek için:
  `docker compose --profile monitoring up -d`.

- Dockerfile `python:3.14-slim`'den `python:3.13-slim`'e geri alındı.
  Dependabot'un Docker imaj bump'ı CI'da (main.yml yalnızca 3.13 ile
  lint/test çalıştırıyor, Docker build etmiyor) yakalanamayan bir hataya
  yol açtı. `.github/dependabot.yml`'a Python imajı için minör/majör
  sürüm güncellemelerini durduran bir `ignore` kuralı eklendi; patch/
  digest (güvenlik) güncellemeleri hâlâ otomatik önerilir. 3.14'e geçiş
  manuel doğrulamadan sonra tekrar denenmeli.

- Akıllı Özetleme (NLP) eklendi (`akilli_ozet()` / `GET /akilli-ozet/<il>`):
  güncel durum ve 5 günlük tahmini kural tabanlı (rule-based) doğal dil
  üretimiyle tek bir Türkçe özet paragrafına, öne çıkan noktalara
  (`anahtarNoktalar`), uyarılara (`uyarilar`: sıcak/soğuk/rüzgar eşiği
  aşımı) ve basit bir sıcaklık trendine (`trend`) çevirir. Bir dil
  modeli/ML kullanmaz; MGM'nin resmi bir metin ürünü değildir.

## [0.1.0] - İlk PyPI sürümü

`mgm_client.py`, `mgm-tr` adıyla bağımsız bir Python paketi olarak
PyPI'a yayınlandı. HTTP sunucu (`app.py`/Flask) olmadan, sadece
`requests` + `tzdata` ile çalışır.

İçerdiği başlıca özellikler (hepsi bu sürümden önce, `app.py` REST
API'sinin arka planında geliştirildi):

- Güncel durum, günlük/saatlik tahmin, akıllı il/ilçe arama
- Hava kalitesi, polen indeksi, deniz suyu sıcaklığı/dalga durumu
- Gün doğumu/batımı, ay evresi, tarımsal don/kırağı riski
- Türkiye geneli son durum uç noktaları
- Circuit breaker, Redis destekli cache/stale-while-revalidate

Not: Kullanılan uç noktaların büyük kısmı MGM'nin resmi
dokümante edilmiş bir API'si değil, mgm.gov.tr'nin kendi iç
servisleridir. MGM bunları değiştirirse istemcinin güncellenmesi
gerekir.
