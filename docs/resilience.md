MGM'nin sitesinin resmi bir garantisi yoktur. Servis zaman zaman yavaşlayabilir veya kesilebilir. Bu proje, kullanıcıya bunu hissettirmemek için üç katman kullanıyor: cache,
stale-while-revalidate ve circuit breaker. Bu belge üçünün nasıl
çalıştığını ve ilgili tüm ortam değişkenlerini anlatır. Hızlı başlangıç ve
endpoint listesi için [README](../README.md)'ye, Docker/test/CI detayları
için [development.md](development.md)'ye bakınız.

## Önbellek Altyapısı (In-Memory & Redis)

Sistem varsayılan olarak **In-Memory** önbellekleme ile çalışır. İsteğe bağlı olarak **Redis** veya [Redis Stack](https://redis.io/docs/latest/operate/oss_and_stack/install/install-stack/) kullanılabilir.

* **Bağımsız Çalıştırma:** Redis sunucusunu Docker üzerinden başlatmak için:
  `docker run -d --rm -p 6379:6379 redis:7-alpine`
* **Yapılandırma:** `MGM_REDIS_URL` ortam değişkeni tanımlandığında, Redis birincil önbellek katmanı olur ve in-memory katmanını devre dışı bırakır:
  `MGM_REDIS_URL="redis://localhost:6379/0" python app.py`
* **Hata Yönetimi:** Redis'e bağlanılamaması durumunda uygulama başlatılamaz ve hata fırlatır. Redis kullanılmayacaksa bu değişken tanımlanmamalıdır. (`docker compose up` komutu kullanıldığında Redis servisi ve URL değişkeni otomatik olarak yapılandırılır).
* **Zaman Aşımı (Timeout):** Redis istemcisinde maksimum **2 saniyelik** socket ve bağlantı zaman aşımı uygulanır. Bu sayede olası Redis kesintileri veya yavaşlamaları ana istek akışını bloke etmez.

## Stale-While-Revalidate ve Stampede Koruması

Eşzamanlı yüksek trafik altında sistem performansını korumak için önbellekteki verinin yaşam döngüsü iki aşamalı yönetilir:

1. **Taze Dönem (`MGM_CACHE_TTL`):** Veri doğrudan önbellekten anında sunulur.
2. **Bayat Dönem (`MGM_STALE_WHILE_REVALIDATE`):** TTL süresi dolduktan sonra gelen ilk istekte, kullanıcıya mevcut (bayat) veri bekletilmeden dönülür. Eşzamanlı olarak arka planda MGM'ye istek atılarak önbellek güncellenir. Kullanıcı MGM'nin olası yavaşlığından etkilenmez.
3. **Süresi Dolmuş Dönem:** Her iki süre de dolduysa, istek MGM'ye engelleyici (blocking) olarak atılır ve taze veri beklenir.

**Cache Stampede Koruması:** Aynı anahtar için tazeleme gerektiğinde, sistem yalnızca tek bir isteğin arka planda yenileme yapmasına izin verir. SWR mekanizmasını devre dışı bırakmak için `MGM_STALE_WHILE_REVALIDATE=0` ayarlanmalıdır.

## Son Bilinen İyi Değer (LKG — Last-Known-Good)

Normal önbellekten (`MGM_CACHE_TTL` + `MGM_STALE_WHILE_REVALIDATE`, varsayılan toplam 6 dakika; tahmin gibi kendi TTL'i olan verilerde o TTL + SWR) **tamamen ayrı**, çok daha uzun ömürlü bir son çare katmanı. Amaç: uygulama, MGM'nin normal SWR penceresinden daha uzun süren kesintilerinde bile tamamen "çevrimdışı" görünmesin.

* **Ne zaman devreye girer:** Yalnızca hem taze hem bayat (SWR) dönem tükenip gerçek MGM isteği de başarısız olduğunda — yani sistem zaten hata döndürmek üzereyken, hata fırlatmadan hemen önce son çare olarak kontrol edilir. Normal taze/bayat cache akışını hiçbir şekilde etkilemez.
* **Ömrü (`MGM_LKG_TTL_SANIYE`, varsayılan 10800 = 3 saat):** Kasıtlı olarak 24 saat gibi uzun değil — hava durumu saatler içinde anlamlı şekilde değişebileceği için "dünün havası"nı güncelmiş gibi sunmak yanıltıcı olurdu. 3 saat, mevcut `tahmin_ttl_saniye` (5 günlük tahmin önbellek süresi) ile aynı değer — projede zaten "bu kadarlık bir bayatlık kabul edilebilir" kararı verilmiş bir eşik.
* **Nerede saklanır:** Hem bellek içi hem (yapılandırılmışsa) Redis'te ayrı bir anahtar alanında (`<prefix>lkg:<key>`) — Redis'te tutulması, konteyner yeniden başlasa bile (ör. Render'da deploy sırasında) LKG verisinin hayatta kalmasını sağlar.
* **Redis Pipeline:** Her başarılı fetch, normal cache'i VE LKG'yi aynı anda günceller — bu ikisi ayrı ayrı yazılsaydı iki ayrı Redis ağ round-trip'i gerekirdi. `_redis_cift_yaz()`, ikisi de aktifse bu iki `SETEX`'i tek bir Redis pipeline'ında (`redis-py`'nin `pipeline(transaction=False)`'ı) birleştirip tek round-trip'te gönderir — en sık tetiklenen Redis trafiği bu yol olduğu için asıl kazanç burada. LKG kapalıysa (ya da yalnızca biri aktifse) pipeline'a gerek kalmadan doğrudan tek `SETEX` kullanılır.
* **Kapatma:** `MGM_LKG_AKTIF=0` ile tamamen devre dışı bırakılabilir; bu durumda süresi dolmuş dönemden sonraki başarısız istek eskisi gibi doğrudan hataya düşer.
* **İzleme:** Her LKG fallback'i `mgm_cache_result_total{sonuc="lkg_fallback"}` Prometheus sayacını artırır (mevcut Grafana dashboard'undaki "Cache Sonuçları" paneline otomatik yansır) ve bir `logger.warning(...)` kaydı bırakır.

## Circuit Breaker

MGM servisinin art arda hata döndürdüğü durumlarda sistemi korumak için Devre Kesici devreye girer.

* **Durumlar:** Eşik değere ulaşıldığında devre **AÇIK** konuma geçer ve MGM'ye yeni istek atılmaz, doğrudan hata dönülür. Bekleme süresi dolduğunda devre **YARI AÇIK** duruma geçer ve tek bir test isteği atar. İstek başarılı olursa devre **KAPALI** (normal) duruma döner, başarısız olursa tekrar açılır.
* **Önbellek Etkileşimi (Önemli):** Devre kesici **yalnızca ağ isteklerini engeller**, önbellek katmanının önüne geçmez. Devre açıkken önbellekte SWR kapsamında bayat veri varsa, bu veri istemciye sunulmaya devam eder. Arka plandaki gereksiz MGM istekleri kesilmiş olur. Önbellekte veri yoksa istek bekletilmeden reddedilir.
* **İzleme:** Sistem durumu `GET /health` uç noktasındaki `circuit_breaker` alanından (`kapali` | `acik` | `yari-acik`) takip edilebilir.

## Kaynak Sağlığı (`GET /health/kaynaklar`)

Devre kesici yalnızca MGM'yi korur ve istek akışını keser. Açık bir devre "MGM
sorunlu" der ama Open-Meteo, Nominatim gibi diğer kaynakların durumu hakkında
bir şey söylemez. `GET /health/kaynaklar` her dış kaynağı **ayrı ayrı** gösterir:
`mgm`, `open-meteo`, `nominatim`, `ibb`, `sunrise-sunset`, `piri-reis`.

* **Pasif izleme:** Aktif yoklama (probe) yapılmaz; yalnızca gerçek trafikte
  önbelleğe takılmayıp ağa giden isteklerin sonucu kaydedilir. SWR arka plan
  yenilemeleri de dahildir, cache isabetleri değildir. Bu yüzden hiç istek
  atılmamış bir kaynak `bilinmiyor` görünür (ör. yeni başlamış bir process).
* **Durumlar:** `ok` (son istek başarılı), `kararsiz` (1 ile eşik-1 arası ardışık hata),
  `hata` (`MGM_KAYNAK_SAGLIK_HATA_ESIGI` ve üzeri ardışık hata, varsayılan 3).
  Bir başarı ardışık hata sayacını sıfırlar; toplam sayaçlar korunur.
* **Alanlar:** `son_basarili` / `son_hata` (UTC ISO 8601), `son_basarili_yas_saniye`,
  `son_hata_turu`, `ardisik_hata`, `basarili_toplam`, `hata_toplam`, `son_gecikme_ms`,
  `ortalama_gecikme_ms` (üstel hareketli ortalama, α = 0.2).
* **Hata mesajı döndürülmez.** Yalnızca tür (`ConnectTimeout`, `http_503` gibi)
  saklanır: mesajlar URL ve sorgu parametreleri (ör. Nominatim'de kullanıcının
  koordinatları) içerebilir ve uç nokta kimlik doğrulamasızdır.
* **Probe olarak kullanmayın.** Kaynaklar bozuk olsa bile HTTP 200 döner
  (`durum: degraded`, `hatali_kaynaklar` listesi). Üçüncü taraf kesintisinin
  servisi gereksiz yere yeniden başlatmasını önlemek için yük dengeleyici/orkestratör
  probu `GET /health` olmalıdır. Uç nokta rate limit ve ETag'den muaftır.
* **Devre kesiciyle ilişkisi:** Devre açıkken ağa gitmeden reddedilen istekler
  kaynak hatası sayılmaz (kaynak hakkında yeni bilgi yoktur); bu durum zaten
  `circuit_breaker` alanında görünür.
* **Piri Reis ayrı kaynaktır.** `pirireis.mgm.gov.tr` farklı bir host olduğu için
  MGM'den bağımsız izlenir. (Önceki sürümlerde cache anahtarı `mgm` etiketi
  taşıyordu; etiket değiştiği için deploy sonrası Piri Reis verisi bir kez yeniden
  çekilir, kalıcı bir etkisi yoktur.)

Prometheus metrikleri için [monitoring.md](monitoring.md#kaynak-sağlık-metrikleri).

## Dinamik TTL Yapılandırması (`guncel_durum`, Deneysel)

MGM istasyon ölçümleri, gözlemsel olarak genellikle her saat başını birkaç dakika geçe (örn. 14:08, 15:07) güncellenmektedir. Bu döngüyü yakalamak için yalnızca `guncel_durum()` uç noktasında zamana duyarlı dinamik TTL uygulanır (tahmin, deniz, hava kalitesi gibi veriler kendi sabit TTL'lerini, il listesi ve geocoding `MGM_CACHE_TTL`'i kullanır).

* **Sıcak Pencere (`MGM_GUNCEL_SICAK_TTL_SANIYE` - Varsayılan: 120):** Saat başlarındaki veri değişimlerini hızlıca yakalamak için TTL kısa tutulur.
* **Soğuk Pencere (`MGM_GUNCEL_SOGUK_TTL_SANIYE` - Varsayılan: 1800):** MGM'nin veri yayınlamadığı saat ortalarında gereksiz ağ isteklerini ve revalidation işlemlerini azaltmak için TTL 30 dakikaya uzatılır. Üst sınır, son sıcak pencerenin bitişinden bu yana geçen süredir: 14:04'te alınan ölçüm 14:20'de taze sayılmaz, 14:16'da alınan sayılır.
* **Zaman Bazlı Hesaplama:** TTL, verinin yazıldığı an değil, okunduğu anki saate göre (`Europe/Istanbul` saat diliminde) hesaplanır. Yeni bir saate geçildiğinde kayıt otomatik olarak bayat kabul edilir ve revalidation tetiklenir. Bu işlem için standart Python kütüphanesi `zoneinfo` ve `tzdata` bağımlılığı kullanılır.
* **Kapatma:** `MGM_CACHE_TTL=0` veya `MGM_GUNCEL_DINAMIK_TTL=0` ayarlanarak dinamik TTL devre dışı bırakılabilir, bu durumda statik TTL geçerli olur.

## Yedek Veri Kaynağı (Open-Meteo Fallback)

MGM API'sinde yaşanabilecek olası kesintilerde, sistemin tamamen hizmet dışı kalmasını önlemek amacıyla yedek olarak ücretsiz [Open-Meteo](https://open-meteo.com) servisi kullanılmaktadır.

### Kapsam ve Davranış

* **Sadece Anlık Veri:** Yedek sistem yalnızca `GET /guncel` uç noktası ve anlık durum verileri için devreye girer. Saatlik veya 5 günlük tahminleri kapsamaz. 
* **HTTP 200 Yanıtı:** Kesinti anında `GET /hava-durumu` uç noktası hata fırlatmaz ve başarılı yanıt (`200 OK`) dönmeye devam eder. Bu senaryoda anlık durum verisi (`guncel`) Open-Meteo'dan sağlanırken, tahmin verisi (`tahmin`) boş bir liste `[]` olarak döner.

### Veri Kaynağını Tespit Etme

API yanıtlarındaki `kaynak` alanı, verinin hangi servisten sağlandığını açıkça belirtir:

```json
{ "kaynak": "mgm" }         // Sistem normal çalışıyor
{ "kaynak": "open-meteo" }  // MGM'ye ulaşılamadı, yedek sistem devrede
```

## İl ve İlçe Sorgulama Davranışı

MGM altyapısı gereği, il ve ilçe sorgularında belirli kısıtlamalar bulunmaktadır:

* **Sadece İl ile Sorgulama:** `GET /istasyonlar/<il>` gibi sadece il parametresi içeren istekler, o ilin tüm ilçelerini **listelemez**. Bunun yerine MGM'nin o il için belirlediği **varsayılan istasyonun** (örneğin İstanbul için sadece Bakırköy) verilerini döner.
* **İlçe Sorgulama:** Belirli bir ilçenin verisine ulaşmak için ilçe adının açıkça (parametre olarak) belirtilmesi zorunludur. 
* **İlçe Listeleme:** Sistemin "bir ildeki tüm ilçeleri listele" gibi bir uç noktası bulunmamaktadır, çünkü MGM tarafında toplu ilçe listesi sunan bir servis yoktur.

---

## Akıllı Arama (`/ara`)

`/ara?q=...` esnek metin girdilerini kabul eden üç aşamalı bir arama motoru kullanır

**Desteklenen Sorgu Tipleri:**
1. **İl Adı:** Sadece il adı girildiğinde (ör. `q=ankara`) toleranslı arama yapılarak sonuç anında döndürülür.
2. **İl/İlçe Formatı:** Sorgu içinde `/`, `,` veya boşluk kullanılarak lokasyon belirtilebilir (ör. `kadikoy/istanbul`). Sistem bu parçaları analiz edip doğru il ve ilçeyi eşleştirir.
3. **Serbest Metin (Geocoding):** Doğrudan bir bölge veya semt adı girildiğinde (ör. `maslak` veya `maslak itü`), sistem Open-Meteo API'sini kullanarak lokasyonu tespit eder.

**Dönüş Davranışları:**
* Bulunan lokasyonun MGM'de karşılığı varsa standart hava durumu verisi döner.
* MGM'de karşılığı yoksa, o bölgenin anlık durumu Open-Meteo üzerinden sağlanır (`tahmin` listesi boş döner).
* Eğer aranan kelime çok genel bir ifadeyse ve farklı illerde birden fazla karşılığı varsa, sistem hatalı tahmin yapmak yerine seçenekleri listeleyerek `durum: "belirsiz"` yanıtı döner.

## Konum Bazlı Arama (`/konum`)

Verilen enlem ve boylam koordinatları üzerinden hava durumu bilgisini getirir. MGM doğrudan koordinat tabanlı arama desteklemediği için sistem arka planda ters coğrafi kodlama (reverse geocoding) kullanır.

### Çalışma Mantığı

1. Girilen koordinatlar [Nominatim](https://nominatim.org) kullanılarak il ve ilçe bilgisine dönüştürülür.
2. Tespit edilen il/ilçe verisiyle MGM üzerinden hava durumu sorgulanır ve detaylı veri döner
3. **Yedek Sistem:** Eğer verilen koordinatlar Türkiye sınırları dışında veya deniz üzerindeyse veya MGM'de karşılığı bulunmayan bir lokasyonsa, anlık hava durumu verisi otomatik olarak **Open-Meteo** servisinden sağlanır

> **Rate Limiting hakkında:**
> Bu uç nokta, arka planda ücretsiz Nominatim sunucularını kullandığı için saniyede 1 istek limitiyle çalışır. Projenin yerleşik Cache ve SWR yapısı tekrarlayan istekleri önleyerek bu limiti korur. Yüksek trafikli bir ortama dağıtım yapacaksanız kendi Nominatim sunucunuzu kurmanız veya alternatif bir servis kullanmanız önerilir
>
> **Nominatim cache'i:** Koordinatlar cache anahtarına girmeden önce 3 ondalık basamağa (≈110 m) yuvarlanır ve Nominatim'e de yuvarlanmış değer sorulur. Telefon GPS'i aynı yerde dururken bile son basamaklarda oynadığı için ham koordinatla cache isabeti neredeyse hiç olmazdı. "Adres bulunamadı" sonucu (deniz vb.) de cache'lenir, böylece aynı noktayı tekrar tekrar Nominatim'e sormaz. Nominatim'e giden konum bilgisi de bu yüzden ~110 m hassasiyete iner. Bağlantı hatası cache'lenmez, sonraki istek yeniden dener.

## Meteorolojik Uyarılar (`/uyarilar`) - Deneysel

Sistem, doğrulanmamış veri yapıları üzerinde hatalı dönüşümler (mapping) yapmamak adına, MGM'den dönen uyarı verilerini hiçbir alan adını değiştirmeden doğrudan istemciye iletir (passthrough). 

MGM'nin resmi MeteoUYARI sistemine (mgm.gov.tr/meteouyari) göre beklenen kavramsal şema şu şekildedir:

* **Şiddet (Renk Kodları):** Yeşil (Tehlike Yok) → Sarı (Potansiyel Tehlike) → Turuncu (Tehlikeli) → Kırmızı (Çok Tehlikeli)
* **Hadise Tipi:** Soğuk, Sıcak, Sis, Zirai Don, Buzlanma ve Don, Toz Taşınımı, Kar Erimesi, Çığ, Kar, Gökgürültülü Sağanak Yağış, Rüzgar, Yağmur
* **Kapsam:** Bugün ve Yarın (İl/İlçe bazlı)

> **Not:** Geliştirme sürecinde aktif bir meteorolojik uyarı bulunmadığından, MGM'nin JSON yanıtındaki kesin alan (field) isimleri henüz tam olarak doğrulanmamış ve haritalanmamıştır. Bu nedenle veri olduğu gibi aktarılır.

### İl Bazlı Filtreleme Davranışı

Sorgu içinde gönderilen `il` parametresi MGM sunucularına doğrudan iletilir. Ancak aktif uyarı eksikliği nedeniyle MGM'nin uç noktasında bu filtrelemenin çalışıp çalışmadığı henüz doğrulanamamıştır. MGM'nin bu parametreyi yoksayması senaryosunda sistem hata fırlatmaz. En kötü senaryoda herhangi bir filtre uygulanmamış tam uyarı listesini döndürür.

## Environment Variables

Sistemin ağ istekleri, önbellek stratejileri, güvenlik politikaları ve sunucu ayarları ortam değişkenleri üzerinden yapılandırılmaktadır. Tüm değişkenlerin varsayılan değerleriyle birlikte listelendiği örnek bir şablon için [`.env.example`](../.env.example) dosyasına göz atınız.

### 1. MGM İstemcisi (Timeout ve Retry)

MGM uç noktalarına yapılan isteklerin zaman aşımı ve hata durumundaki yeniden deneme davranışlarını kontrol eder.

| Değişken | Varsayılan Değer |
|---|---|
| `MGM_TIMEOUT` | `10` |
| `MGM_RETRY_TOTAL` | `3` |
| `MGM_RETRY_BACKOFF` | `0.3` |

### 2. Önbellek ve SWR Katmanı

In-memory veya Redis önbellek altyapısının TTL sürelerini ve kapasite sınırlarını belirler

| Değişken | Varsayılan Değer |
|---|---|
| `MGM_CACHE_TTL` | `60` |
| `MGM_STALE_WHILE_REVALIDATE` | `300` |
| `MGM_CACHE_MAX_ENTRIES` | `512` |
| `MGM_LKG_AKTIF` | `1` |
| `MGM_LKG_TTL_SANIYE` | `10800` |
| `MGM_REDIS_URL` | *(Tanımsız - Redis Kapalı)* |
| `MGM_REDIS_PREFIX` | `mgm-cache` |

### 3. Circuit Breaker

Hata oranları yükseldiğinde MGM sunucularına giden yükü kesmek için kullanılan eşik ve bekleme değerlerini içerir.

| Değişken | Varsayılan Değer |
|---|---|
| `MGM_CIRCUIT_BREAKER_FAILURE_THRESHOLD` | `5` |
| `MGM_CIRCUIT_BREAKER_WINDOW_SECONDS` | `30` |
| `MGM_CIRCUIT_BREAKER_OPEN_SECONDS` | `60` |
| `MGM_KAYNAK_SAGLIK_HATA_ESIGI` | `3` (kaynağın `hata` sayılması için ardışık hata sayısı, bkz. [Kaynak Sağlığı](#kaynak-sağlığı-get-healthkaynaklar)) |

### 4. CORS ve Güvenlik

| Değişken | Varsayılan Değer |
|---|---|
| `APP_CORS_ALLOW_ORIGIN` | `*` |

`APP_CORS_ALLOW_ORIGIN`, `"*"` ya da
virgülle ayrılmış bir origin whitelist'i (`https://a.com,https://b.com`)
olabilir. Whitelist modunda sunucu, isteğin `Origin` header'ını
listeyle karşılaştırır; eşleşirse o origin `Access-Control-Allow-Origin`
olarak birebir yansıtılır ve `Vary: Origin` eklenir (paylaşımlı
cache'lerin origin bazında ayrım yapması için — bkz. ETag bölümü),
eşleşmezse header hiç eklenmez ve tarayıcı yanıtı JS'e açmaz. Genel/
salt-okunur uç noktalar için `"*"` makul bir varsayılandır çünkü
`Authorization` header'ı çerezler gibi zımnen taşınmaz (CSRF benzeri
bir risk oluşturmaz); favoriler/alerts gibi token gerektiren uç
noktalara özel bir frontend'den erişiyorsanız whitelist modunu
kullanmanız önerilir.

> **Headers:** Sunucu, tüm API yanıtlarına otomatik olarak `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` ve `Content-Security-Policy` güvenlik başlıklarını ekler.

### 5. Rate Limit

| Değişken | Varsayılan Değer |
|---|---|
| `APP_RATE_LIMIT_WINDOW_SECONDS` | `60` |
| `APP_RATE_LIMIT_MAX_REQUESTS` | `60` |

> **Limit Aşımı:** Aynı IP adresi üzerinden belirlenen zaman penceresi içinde (window) maksimum limit aşıldığında sistem `429 Too Many Requests` hatası döndürür. (Not: `/health`, `/docs` ve `/openapi.yaml` uç noktaları bu sınırlamadan muaftır).

### 6. Sunucu Yapılandırması

Uygulamanın ağ üzerinde nasıl ayağa kalkacağını ve hangi sunucu motorunu kullanacağını belirler.

| Değişken | Varsayılan Değer |
|---|---|
| `APP_HOST` | `0.0.0.0` (Docker) / `127.0.0.1` (Yerel) |
| `APP_PORT` | `5000` |
| `APP_SERVER` | `waitress` |
| `APP_WAITRESS_THREADS` | `16` |
| `FLASK_DEBUG` | *(Sadece `APP_SERVER=flask` iken aktiftir)* |

## Paylaşılan Thread Havuzu (`/toplu`, `/favoriler/<liste_id>`)

Birden çok sorguyu tek istekte paralel çözen bu iki uç nokta, artık
uygulama ömrü boyunca yaşayan **tek ve sabit boyutlu** bir
`ThreadPoolExecutor` paylaşır (her istekte yeni bir havuz açıp
kapatmak yerine). Bunun iki somut faydası vardır:

* **Daha az overhead** — thread oluşturma/yok etme maliyeti her
  istekte tekrar ödenmez.
* **Öngörülebilir kaynak tavanı** — eski yaklaşımda N eşzamanlı
  `/toplu` isteği, her biri kendi (en fazla 10 worker'lı) havuzunu
  açtığı için toplam thread sayısı sınırsız büyüyebiliyordu; artık
  tüm eşzamanlı batch istekleri aynı sabit boyutlu havuzu paylaşır.

`MGMWeather` istemcisi thread-safe olduğu için bu paylaşım güvenlidir.
Havuz boyutu `APP_TOPLU_MAX_WORKERS` ile ayarlanır (varsayılan 20).
Bununla birlikte, `requests.Session`'daki alttaki HTTP connection
pool'u da (`MGM_HTTP_POOL_MAXSIZE`, varsayılan 20) en az bu kadar
büyük tutulmalıdır — aksi halde worker sayısı pool boyutunu aşarsa
istekler `HTTPAdapter` seviyesinde sıraya girer ve paralelliğin
faydası azalır.

## HTTP Önbelleği (ETag / 304 Not Modified)

Sunucu tarafındaki (in-memory/Redis) önbellekten bağımsız olarak, her
başarılı `GET` yanıtı bir `ETag` header'ı ile döner. İstemci bir
sonraki istekte aynı `ETag`'i `If-None-Match` header'ında gönderirse
ve veri değişmediyse sunucu tüm JSON gövdesini tekrar göndermek
yerine boş gövdeli `304 Not Modified` döner — tekrarlanan isteklerde
(örn. bir mobil uygulamanın aynı ili periyodik olarak yoklaması)
bant genişliğinden tasarruf sağlar.

* `ETag`, yanıt gövdesinin hash'inden üretilir (Werkzeug'un
  `Response.add_etag()`/`make_conditional()` yardımcıları kullanılır);
  ayrıca standart bir `Cache-Control: no-cache` gönderilir — istemci
  yanıtı önbellekleyebilir ama her seferinde `If-None-Match` ile
  doğrulamalıdır (arka plandaki verinin taze olup olmadığından
  bağımsız olarak asla "sessizce" bayat veri sunulmaz).
* Yalnızca başarılı (`200`), akışsız `GET` yanıtlarına uygulanır.
  `/health` ve `/metrics` her zaman güncel olması gereken/her istekte
  değişen uç noktalar olduğu için kapsam dışıdır.
* Hata yanıtları (4xx/5xx) ve `POST` istekleri ETag almaz.

```bash
curl -i "http://127.0.0.1:5000/hava-durumu/Istanbul" | grep -i etag
# ETag: "8f14e45fceea167a5a36dedd4bea2543"

curl -i "http://127.0.0.1:5000/hava-durumu/Istanbul" \
  -H 'If-None-Match: "8f14e45fceea167a5a36dedd4bea2543"'
# HTTP/1.1 304 NOT MODIFIED
```