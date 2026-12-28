"""
app.py
------
mgm_client.MGMWeather sınıfını basit bir REST API olarak dışarı açan
Flask uygulaması.

Çalıştırma:
    pip install -r requirements.txt
    python app.py
    # varsayılan olarak http://127.0.0.1:5000 üzerinde çalışır

Uç noktalar:
    GET /istasyonlar/<il>
        -> İldeki tüm istasyonları listeler

    GET /ilceler/<il>
        -> İlin MGM'deki tüm ilçeleri

    GET /guncel/<il>?ilce=<ilce>
        -> Anlık hava durumu

    GET /tahmin/<il>?ilce=<ilce>
        -> 5 günlük tahmin

    GET /hava-durumu/<il>?ilce=<ilce>
        -> Güncel durum + tahmin + gün doğumu ve batımı

    GET /hava-kalitesi/<il>?ilce=<ilce>
        -> Anlık UV indeksi ve hava kalitesi (PM10, PM2.5, NO2).
           İstanbul için öncelik İBB'nin resmi ölçüm ağındadır,
           PM2.5/UV ve İBB'nin kapsamadığı yerler Open-Meteo'dan gelir.

    GET /gun-ay-bilgisi/<il>?ilce=<ilce>
        -> Verilen il/ilçe (koordinat) için gün doğumu, gün batımı
           (yerelde hesaplanır) ve ay evresi. /hava-durumu yanıtına da
           "ayEvresi" alanı olarak otomatik eklenir.

    GET /sondurum/en-dusuk-sicakliklar?tarih=YYYY-MM-DD
    GET /sondurum/en-yuksek-sicakliklar?tarih=YYYY-MM-DD
        -> Türkiye geneli, tüm istasyonlar için gerçekleşen en düşük/
           en yüksek sıcaklıklar. tarih verilmezse en güncel gün.

    GET /sondurum/toplam-yagis?tarih=YYYY-MM-DD
        -> Türkiye geneli toplam yağış ,tarih verilmezse en güncel gün.

    GET /sondurum/kar-kalinliklari
        -> Türkiye geneli anlık kar yüksekliği, tarih parametresi yok.

    GET /sondurum/son-gozlemler
        -> İl merkezlerinde anlık ölçüm (sıcaklık, nem, yağış, rüzgar,
           basınç, hadise).

    GET /polen/<il>?ilce=<ilce>
        -> Anlık polen ve alerji indeksi (çimen, huş, kızılağaç, pelin otu,
           zeytin, ambrosia). Open-Meteo Air Quality API (CAMS Avrupa)
           üzerinden. Sezon dışı/kapsam dışı türler için "Veri Yok"
           döner. Seviyeler yaklaşık olaraktır

    GET /deniz/<il>?ilce=<ilce>&lat=&lon=
        -> Deniz suyu sıcaklığı ÖNCELİKLE MGM'nin Piri Reis istasyon verisinden,
           başarısız olursa Open-Meteo Marine API'sinden gelir
           dalga verisi her zaman Open-Meteo'dan gelir (Piri Reiste yok).
           "kaynaklar" alanı hangi verinin nereden geldiğini gösterir.
           Kıyıya daha yakın bir koordinat için isteğe bağlı ?lat=&lon= ile override
           edilebilir. İkisi de kapsam dışıysa tüm alanlar null döner
           "kapsamDisi": true ile işaretlenir

    GET /map/geojson
        -> Türkiye il sınırları (GeoJSON) + MGM son durum sıcaklıkları
           birleştirilmiş, doğrudan Leaflet/Mapbox'a beslenebilecek
           tek bir FeatureCollection.

    GET /don-uyarisi/<il>?ilce=<ilce>
        -> Tarımsal don/kırağı riski: 5 günlük tahminin en düşük
           sıcaklığına dayalı sezgisel risk sınıflandırması + düşük
           rüzgar/yüksek nem koşullarında kırağı uygunluk işareti.

    GET /akilli-ozet/<il>?ilce=<ilce>
        -> Akıllı Özetleme (NLP): güncel durum + 5 günlük tahmini kural
           tabanlıdoğal dil üretimiyle tek bir Türkçe özet
           paragrafına ("ozet"), öne çıkan noktalara, uyarılara ve basit
           bir sıcaklık trendine ("trend") çevirir.

    POST /favoriler
        -> Yeni public liste_id ile manage_token ve read_token üretir.

    POST /favoriler/<liste_id>
        -> {"sorgu": "kadikoy/istanbul"} gövdesiyle bir favori ekler.
           Authorization: Bearer <manage_token> gerekir. Liste başına en fazla
           APP_FAVORI_MAX_KAYIT (varsayılan 30) kayıt.

    DELETE /favoriler/<liste_id>
        -> {"sorgu": "kadikoy/istanbul"} gövdesiyle bir favoriyi siler.

    GET /favoriler/<liste_id>
        -> Listedeki tüm sorgular için hava durumunu tek istekte döner
           Authorization: Bearer <read_token> gerekir.


    GET /favoriler/<liste_id>/liste
        -> Hava durumu çekmeden, yalnızca kayıtlı sorguları döner
           (hafif, liste yönetimi arayüzleri için). read_token gerekir.

    Kalıcılık: REDIS_URL tanımlıysa favoriler Redis'te tutulur.
    Redis yoksa belleğe düşülür. Yalnızca tek worker/geliştirme
    ortamı için uygundur

    POST /alerts/<liste_id>
        -> {"tur": "weather.temp_threshold", "il": "İstanbul",
           "webhookUrl": "https://...", "esik": 38, "yon": "ustunde"}
           gövdesiyle bir alert kaydı ekler. manage_token gerekir.
           Desteklenen "tur" değerleri:
           weather.temp_threshold, weather.wind_gust_exceeded,
           weather.rain_threshold, weather.rain_started,
           weather.rain_stopped, weather.warning_issued,
           weather.frost_risk. Liste başına en fazla APP_ALERT_MAX_KAYIT
           kayıt.

    DELETE /alerts/<liste_id>/<alert_id>
        -> Bir alert kaydını siler. manage_token gerekir.

    GET /alerts/<liste_id>
        -> Listedeki tüm alert kayıtlarını döner. read_token gerekir.

    POST /api/v1/alerts/check
        -> Authorization: Bearer <CRON_SECRET> header'ıyla korunur.
           Kayıtlı tüm alertleri değerlendirir, tetiklenenler için
           webhookUrl'e POST atar. Sunucu içinde zamanlayıcı yok,
           uç nokta dışarıdan periyodik çağrılmalıdır. Test
           amaçlı ENABLE_INTERNAL_SCHEDULER=true ile isteğe bağlı bir
           APScheduler tabanlı iç zamanlayıcı da açılabilir.

Rate limiting:
    IP başına APP_RATE_LIMIT_MAX_REQUESTS istek /
    APP_RATE_LIMIT_WINDOW_SECONDS saniye içinde. /map/geojson soğuk
    cache'te 81 il için paralel istek attığından ayrı ve daha sıkı bir
    limite tabidir.
    Redis yapılandırılmışsa (REDIS_URL) sayaç Redis'te tutulur ve tüm
    worker/instance'lar arasında paylaşılır. Redis yoksa/erişilemezse
    belleğe düşülür

Örnek:
    curl "http://127.0.0.1:5000/hava-durumu/Istanbul?ilce=Bakirkoy"
"""

from __future__ import annotations

import datetime as _dt
import ipaddress
import json
import logging
import os
import re
import socket  # noqa: F401 - app.py'de doğrudan çağrılmaz, testler
import threading
import time
import uuid
from atexit import register as _cikista_calistir
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import SplitResult

import requests  # noqa: F401
from flask import Flask, Response, g, has_request_context, jsonify, request
from flask_compress import Compress
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, ValidationError

from api.alerts import (
    AlertWebhookError,
    parse_webhook_url,
    resolve_safe_ips,
    send_webhook,
    validate_webhook_target,
)
from api.alerts import (
    event_id as alert_event_id,
)
from api.auth import ListeYetkiService
from api.middleware import RateLimiter, route_limit_setting, validate_date_range, validate_json_body
from api.models import (
    AlertGovdeModel,
    FavoriGovdeModel,
    FavoriListeEkleModel,
    KonumSorguModel,
    ListeOlusturModel,
    SerbestAramaModel,
    TarihSorguModel,
    TopluGovdeModel,
    WebhookPayloadModel,
)
from mgm_client import MGMWeather, MGMWeatherError, MGMYerBulunamadiError, turkiye_illeri
from weather_provider import MGMAdapter, WeatherProvider

app = Flask(__name__)

# Bu çağrı olmadan logger.info() çağrıları varsayılan
# Python davranışı gereği yutar. yalnızca warning stderr'e düşer.
# basicConfig() burada dışarıdan ayrı bir logging
# yapılandırması yapılmadıkça uygulamanın hiçbir şeyi loglamıyormuş gibi
# görünmesini engeller. LOG_LEVEL ile seviyesi ayarlanabilir

class _RequestIdFiltresi(logging.Filter):
    """Her log kaydına aktif isteğin `request_id`'sini ekler. Flask
    request context'i olmayan yerlerde (ör. mgm_client'ın arka plan
    yenileme thread'i, uygulama başlangıcı) "-" ile işaretlenir."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = g.request_id if has_request_context() and "request_id" in g else "-"
        return True


class _JsonFormatter(logging.Formatter):
    """LOG_FORMAT=json için yapılandırılmış tek satırlık JSON log çıktısı."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "zaman": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "seviye": record.levelname,
            "logger": record.name,
            "mesaj": record.getMessage(),
            "requestId": getattr(record, "request_id", "-"),
        }
        if record.exc_info:
            payload["hata"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


_log_handler = logging.StreamHandler()
_log_handler.addFilter(_RequestIdFiltresi())
if os.getenv("LOG_FORMAT", "text").strip().lower() == "json":
    _log_handler.setFormatter(_JsonFormatter())
else:
    _log_handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s")
    )
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), handlers=[_log_handler])
logger = logging.getLogger(__name__)
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# gzip/br response compression.
app.config["COMPRESS_MIMETYPES"] = [
    "application/json",
    "application/yaml",
    "text/html",
]
Compress(app)
# NOT: `mgm`, somut MGMWeather sınıfına değil soyut `WeatherProvider`
# arayüzüne göre tiplenir (Adapter Pattern, bkz. weather_provider.py).
# app.py'deki tüm `mgm.xxx(...)` çağrıları MGMWeather'ı değil bu
# arayüzü hedefler; MGM tamamen değişirse tek değişecek yer burasıdır.
_mgm_istemcisi = MGMWeather(
    timeout=int(os.getenv("MGM_TIMEOUT", "10")),
    retry_total=int(os.getenv("MGM_RETRY_TOTAL", "3")),
    retry_backoff=float(os.getenv("MGM_RETRY_BACKOFF", "0.3")),
    cache_ttl_seconds=int(os.getenv("MGM_CACHE_TTL", "60")),
    cache_max_entries=int(os.getenv("MGM_CACHE_MAX_ENTRIES", "512")),
    stale_while_revalidate_seconds=int(
        os.getenv("MGM_STALE_WHILE_REVALIDATE", "300")
    ),
    circuit_breaker_failure_threshold=int(
        os.getenv("MGM_CIRCUIT_BREAKER_FAILURE_THRESHOLD", "5")
    ),
    circuit_breaker_window_seconds=float(
        os.getenv("MGM_CIRCUIT_BREAKER_WINDOW_SECONDS", "30")
    ),
    circuit_breaker_open_seconds=float(
        os.getenv("MGM_CIRCUIT_BREAKER_OPEN_SECONDS", "60")
    ),
    kaynak_saglik_hata_esigi=int(os.getenv("MGM_KAYNAK_SAGLIK_HATA_ESIGI", "3")),
    guncel_dinamik_ttl_aktif=os.getenv("MGM_GUNCEL_DINAMIK_TTL", "1") not in {"0", "false", "False"},
    guncel_sicak_pencere_baslangic_dk=int(
        os.getenv("MGM_GUNCEL_SICAK_PENCERE_BASLANGIC_DK", "5")
    ),
    guncel_sicak_pencere_bitis_dk=int(
        os.getenv("MGM_GUNCEL_SICAK_PENCERE_BITIS_DK", "15")
    ),
    guncel_sicak_ttl_saniye=int(os.getenv("MGM_GUNCEL_SICAK_TTL_SANIYE", "120")),
    guncel_soguk_ttl_saniye=int(os.getenv("MGM_GUNCEL_SOGUK_TTL_SANIYE", "1800")),
    guncel_gece_baslangic_saat=int(os.getenv("MGM_GUNCEL_GECE_BASLANGIC_SAAT", "0")),
    guncel_gece_bitis_saat=int(os.getenv("MGM_GUNCEL_GECE_BITIS_SAAT", "6")),
    guncel_gece_ttl_saniye=int(os.getenv("MGM_GUNCEL_GECE_TTL_SANIYE", "3600")),
    tahmin_ttl_saniye=int(os.getenv("MGM_TAHMIN_TTL_SANIYE", "10800")),
    hava_kalitesi_ttl_saniye=int(os.getenv("MGM_HAVA_KALITESI_TTL_SANIYE", "600")),
    ibb_istasyon_ttl_saniye=int(os.getenv("MGM_IBB_ISTASYON_TTL_SANIYE", "21600")),
    ibb_max_mesafe_km=float(os.getenv("MGM_IBB_MAX_MESAFE_KM", "40")),
    geojson_sinir_ttl_saniye=int(
        os.getenv("MGM_GEOJSON_SINIR_TTL_SANIYE", str(30 * 24 * 3600))
    ),
    harita_sicaklik_ttl_saniye=int(
        os.getenv("MGM_HARITA_SICAKLIK_TTL_SANIYE", "600")
    ),
    deniz_ttl_saniye=int(os.getenv("MGM_DENIZ_TTL_SANIYE", "1800")),
    sondurum_ttl_saniye=int(os.getenv("MGM_SONDURUM_TTL_SANIYE", "1800")),
    uyari_ttl_saniye=int(os.getenv("MGM_UYARI_TTL_SANIYE", "300")),
    ilce_katalogu_ttl_saniye=int(os.getenv("MGM_ILCE_KATALOGU_TTL_SANIYE", str(7 * 24 * 3600))),
    piri_reis_ttl_saniye=int(os.getenv("MGM_PIRI_REIS_TTL_SANIYE", "1800")),
    piri_reis_max_mesafe_km=float(os.getenv("MGM_PIRI_REIS_MAX_MESAFE_KM", "60")),
    redis_url=os.getenv("REDIS_URL") or os.getenv("MGM_REDIS_URL") or None,
    redis_prefix=os.getenv("MGM_REDIS_PREFIX", "mgm-cache:"),
    http_pool_maxsize=int(os.getenv("MGM_HTTP_POOL_MAXSIZE", "20")),
    lkg_aktif=os.getenv("MGM_LKG_AKTIF", "1") not in {"0", "false", "False"},
    lkg_ttl_saniye=int(os.getenv("MGM_LKG_TTL_SANIYE", "10800")),
)
mgm: WeatherProvider = MGMAdapter(_mgm_istemcisi)
CORS_ALLOW_ORIGIN = os.getenv("APP_CORS_ALLOW_ORIGIN", "*")
# Virgülle ayrılmış whitelist desteği: "https://a.com, https://b.com".
# "*" (varsayılan) tüm kaynaklara izin verir — genel/salt-okunur bir hava
# durumu API'si için makul bir varsayılandır (Authorization header'ı
# çerezler gibi zımnen taşınmaz, CSRF benzeri bir risk oluşturmaz), ama
# üretimde belirli domain'lere kilitlemek isteyenler için whitelist modu
# aşağıda uygulanır.
CORS_ORIGIN_WHITELIST: frozenset[str] | None = (
    None
    if CORS_ALLOW_ORIGIN.strip() == "*"
    else frozenset(o.strip() for o in CORS_ALLOW_ORIGIN.split(",") if o.strip())
)


def _cors_origin_belirle() -> str | None:
    """Yanıta yazılacak Access-Control-Allow-Origin değerini döner.

    Whitelist modunda (APP_CORS_ALLOW_ORIGIN "*" değilse) isteğin Origin
    header'ı whitelist'teyse o origin birebir yansıtılır (standart CORS
    whitelist deseni); değilse ya da Origin header'ı hiç yoksa (tarayıcı
    dışı istemci, ör. curl/sunucu-sunucu — CORS zaten yalnızca
    tarayıcıları bağlar) None döner ve header hiç eklenmez.
    """
    if CORS_ORIGIN_WHITELIST is None:
        return "*"
    istek_origin = request.headers.get("Origin", "")
    if istek_origin and istek_origin in CORS_ORIGIN_WHITELIST:
        return istek_origin
    return None
RATE_LIMIT_WINDOW = int(os.getenv("APP_RATE_LIMIT_WINDOW_SECONDS", "60"))
RATE_LIMIT_MAX = int(os.getenv("APP_RATE_LIMIT_MAX_REQUESTS", "60"))
MAP_GEOJSON_RATE_LIMIT_MAX = int(
    os.getenv("APP_MAP_GEOJSON_RATE_LIMIT_MAX_REQUESTS", "2")
)
TOPLU_MAX_SORGU = int(os.getenv("APP_TOPLU_MAX_SORGU", "20"))
MAX_JSON_BODY_BYTES = int(os.getenv("APP_MAX_JSON_BODY_BYTES", str(64 * 1024)))
MAX_RESPONSE_BYTES = int(os.getenv("APP_MAX_RESPONSE_BYTES", str(2 * 1024 * 1024)))
MAX_DATE_RANGE_DAYS = int(os.getenv("APP_MAX_DATE_RANGE_DAYS", "31"))

# /toplu ve /favoriler/<liste_id>, birden çok sorguyu paralel çözmek için
# bu havuzu paylaşır. Her istekte yeni bir ThreadPoolExecutor açıp
# kapatmak yerine (thread yaratma/yok etme maliyeti + eşzamanlı istekler
# altında toplam thread sayısının sınırsız büyümesi riski), uygulama
# ömrü boyunca TEK ve SABİT boyutlu bir havuz kullanılır — kaynak
# tavanı öngörülebilir kalır. MGMWeather istemcisi thread-safe'tir.
TOPLU_MAX_WORKERS = int(os.getenv("APP_TOPLU_MAX_WORKERS", "20"))
_TOPLU_HAVUZ = ThreadPoolExecutor(
    max_workers=TOPLU_MAX_WORKERS, thread_name_prefix="toplu-sorgu"
)
_cikista_calistir(_TOPLU_HAVUZ.shutdown, wait=False)

ROUTE_RATE_LIMITS = {
    ("GET", "/hava-durumu"): ("hava-durumu", 60),
    ("POST", "/toplu"): ("toplu", 10),
    ("GET", "/toplu"): ("toplu", 10),
    ("GET", "/map/geojson"): ("map-geojson", 2),
    ("GET", "/gecmis"): ("gecmis", 10),
    ("GET", "/sondurum"): ("gecmis", 10),
    ("POST", "/alerts"): ("alerts", 10),
    ("POST", "/webhook/test"): ("webhook-test", 3),
}
app.config["MAX_CONTENT_LENGTH"] = MAX_JSON_BODY_BYTES

HTTP_ISTEK_SAYAC = Counter(
    "http_requests_total", "Toplam HTTP isteği", ["method", "endpoint", "status"]
)
HTTP_ISTEK_SURESI = Histogram(
    "http_request_duration_seconds", "İstek süresi (saniye)", ["method", "endpoint"]
)
RATE_LIMIT_RED_SAYAC = Counter(
    "mgm_rate_limit_rejected_total", "429 ile reddedilen istek sayısı"
)
CIRCUIT_BREAKER_DURUM_GAUGE = Gauge(
    "mgm_circuit_breaker_state", "0=kapali 1=yari-acik 2=acik (scrape anında okunur)"
)


RATE_LIMIT_BUCKETS: dict[str, deque] = defaultdict(deque)
RATE_LIMIT_KILIT = threading.Lock()
RATE_LIMIT_BUCKETS_MAX_IZLENEN = int(
    os.getenv("APP_RATE_LIMIT_MAX_TRACKED_IPS", "50000")
)
TRUSTED_PROXY_NETWORKS = tuple(
        ipaddress.ip_network(value.strip())
        for value in os.getenv("APP_TRUSTED_PROXY_CIDRS", "").split(",")
        if value.strip()
)
# Waitress varsayılanı 4 thread'dir: MGM yavaşladığında 4 istek tüm sunucuyu
# (/health dahil) bekletir. Thread'ler çoğunlukla ağ beklediği için fazlası ucuz.
WAITRESS_THREADS = max(1, int(os.getenv("APP_WAITRESS_THREADS", "16")))


def _waitress_ayarlari() -> dict:
    """Waitress varsayılan olarak X-Forwarded-* header'larını uygulamaya
    ulaşmadan siler. Güvenilen proxy tanımlıysa header geçirilir; ona yalnızca
    bağlantı bu ağlardan geliyorsa RateLimiter.client_ip() güvenir."""
    return {
        "clear_untrusted_proxy_headers": not TRUSTED_PROXY_NETWORKS,
        "threads": WAITRESS_THREADS,
    }


RATE_LIMIT_REDIS_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return count
"""


def _mgm_redis_durumu():
    musait = bool(getattr(mgm, "_redis_available", False))
    client = getattr(mgm, "redis_client", None)
    prefix = getattr(mgm, "redis_prefix", "mgm-cache:")
    hata_sinifi = getattr(mgm, "_redis_error_cls", None) or Exception
    return (musait and client is not None), client, prefix, hata_sinifi


RATE_LIMITER = RateLimiter(
    _mgm_redis_durumu,
    TRUSTED_PROXY_NETWORKS,
    RATE_LIMIT_BUCKETS_MAX_IZLENEN,
)
RATE_LIMITER.buckets = RATE_LIMIT_BUCKETS


def _rate_limit_bellek_temizle() -> None:
    RATE_LIMITER.cleanup()


def _rate_limit_kontrol(
    ip: str, kapsam: str, limit: int, window_seconds: int
) -> tuple[bool, int, int]:
    return RATE_LIMITER.check(ip, kapsam, limit, window_seconds)


# Hesap/kimlik doğrulama yok: liste_id istemcinin kendi seçtiği bir
# kimliktir cihazda üretilip saklanan bir UUID. liste_id'yi bilen
# herkes o listeyi okur haberiniz olsun
FAVORI_MAX_KAYIT = int(os.getenv("APP_FAVORI_MAX_KAYIT", "30"))
FAVORI_TTL_SANIYE = int(os.getenv("APP_FAVORI_TTL_SANIYE", str(90 * 24 * 3600)))
FAVORI_LISTE_ID_REGEX = re.compile(r"^[A-Za-z0-9_-]{3,64}$")

_REQUEST_ID_DESENI = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
FAVORI_SORGU_MAX_UZUNLUK = 100


_FAVORI_BELLEK: dict[str, dict[str, dict]] = defaultdict(dict)
_FAVORI_BELLEK_KILIT = threading.Lock()
_LISTE_YETKI_BELLEK: dict[str, dict[str, str]] = {}
_LISTE_YETKI_BELLEK_KILIT = threading.Lock()


class FavoriHatasi(Exception):
    """Favoriler özelliğine özgü kullanıcı hataları (limit aşımı, geçersiz girdi vb.)."""


def _favori_liste_id_gecerli(liste_id: str) -> bool:
    return bool(FAVORI_LISTE_ID_REGEX.match(liste_id))


LISTE_YETKI_SERVICE = ListeYetkiService(
    _mgm_redis_durumu,
    _favori_liste_id_gecerli,
    FAVORI_TTL_SANIYE,
    int(os.getenv("APP_ALERT_TTL_SANIYE", str(90 * 24 * 3600))),
    liste_verisini_temizle=lambda *args: _liste_verisini_temizle(*args),
)
LISTE_YETKI_SERVICE.memory = _LISTE_YETKI_BELLEK


def _liste_id_dogrula(liste_id: str):
    """liste_id formatı geçersizse hazır bir (jsonify, 400) yanıtı döner,
    geçerliyse None. Favoriler ve alert route'larında tekrarlanan
    doğrulama bloğunu tek yerden yönetir, çağıran taraf `if hata: return
    hata` ile erken dönüş yapar."""
    if _favori_liste_id_gecerli(liste_id):
        return None
    return jsonify(
        {
            "basarili": False,
            "hata": "liste_id yalnızca harf, rakam, '-' ve '_' içerebilir (3-64 karakter).",
        }
    ), 400


def _liste_yetki_redis_key(liste_id: str, prefix: str) -> str:
    return LISTE_YETKI_SERVICE.redis_key(liste_id, prefix)


def _token_hash(token: str) -> str:
    return LISTE_YETKI_SERVICE.token_hash(token)


def _liste_yetki_olustur(liste_id: str | None = None) -> dict[str, str]:
    try:
        return LISTE_YETKI_SERVICE.create(liste_id)
    except ValueError as exc:
        raise FavoriHatasi(str(exc)) from exc


def _liste_yetki_dogrula(liste_id: str, gereken: str):
    return LISTE_YETKI_SERVICE.authorize(liste_id, gereken)


def _json_govde_dogrula():
    """İstek gövdesi JSON değilse hazır bir (jsonify, 400) yanıtı döner,
    geçerliyse None. Favoriler ve alert route'larında tekrarlanan
    kontrolü tek yerden yönetir."""
    if request.is_json:
        return None
    return jsonify(
        {"basarili": False, "hata": "İstek gövdesi JSON olmalıdır (Content-Type: application/json)."}
    ), 400


def _favori_redis_key(liste_id: str, prefix: str) -> str:
    return f"{prefix}favoriler:{liste_id}"


def _favori_kayit_olustur(sorgu: str) -> dict:
    return {
        "sorgu": sorgu,
        "eklenmeTarihi": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }


def _favori_ekle(liste_id: str, sorgu: str) -> dict:
    sorgu = sorgu.strip()
    if not sorgu:
        raise FavoriHatasi("'sorgu' boş olamaz.")
    if len(sorgu) > FAVORI_SORGU_MAX_UZUNLUK:
        raise FavoriHatasi(f"'sorgu' en fazla {FAVORI_SORGU_MAX_UZUNLUK} karakter olabilir.")
    slug = sorgu.lower()
    kayit = _favori_kayit_olustur(sorgu)
    redis_musait, redis_client, redis_prefix, redis_hata_sinifi = _mgm_redis_durumu()
    if redis_musait:
        try:
            key = _favori_redis_key(liste_id, redis_prefix)
            mevcut_alanlar = {
                alan.decode() if isinstance(alan, bytes) else alan
                for alan in redis_client.hkeys(key)
            }
            if slug not in mevcut_alanlar and len(mevcut_alanlar) >= FAVORI_MAX_KAYIT:
                raise FavoriHatasi(f"Bu listede en fazla {FAVORI_MAX_KAYIT} kayıt olabilir.")
            redis_client.hset(key, slug, json.dumps(kayit, ensure_ascii=False))
            redis_client.expire(key, FAVORI_TTL_SANIYE)
            return kayit
        except redis_hata_sinifi:
            logger.warning("Favori eklenemedi, bellek içi depolamaya düşülüyor.")
    with _FAVORI_BELLEK_KILIT:
        liste = _FAVORI_BELLEK[liste_id]
        if slug not in liste and len(liste) >= FAVORI_MAX_KAYIT:
            raise FavoriHatasi(f"Bu listede en fazla {FAVORI_MAX_KAYIT} kayıt olabilir.")
        liste[slug] = kayit
    return kayit


def _favori_sil(liste_id: str, sorgu: str) -> bool:
    slug = sorgu.strip().lower()
    redis_musait, redis_client, redis_prefix, redis_hata_sinifi = _mgm_redis_durumu()
    if redis_musait:
        try:
            key = _favori_redis_key(liste_id, redis_prefix)
            silindi = redis_client.hdel(key, slug)
            return bool(silindi)
        except redis_hata_sinifi:
            logger.warning(
                "Favori silinemedi, bellek içi depolamaya düşülüyor."
            )

    with _FAVORI_BELLEK_KILIT:
        liste = _FAVORI_BELLEK.get(liste_id, {})
        if slug in liste:
            del liste[slug]
            return True
    return False


def _favori_listele(liste_id: str) -> list[dict]:
    redis_musait, redis_client, redis_prefix, redis_hata_sinifi = _mgm_redis_durumu()
    if redis_musait:
        try:
            key = _favori_redis_key(liste_id, redis_prefix)
            ham = redis_client.hgetall(key)
            sonuc = []
            for deger in ham.values():
                try:
                    sonuc.append(json.loads(deger))
                except (json.JSONDecodeError, TypeError):
                    continue
            return sorted(sonuc, key=lambda k: k.get("eklenmeTarihi") or "")
        except redis_hata_sinifi:
            logger.warning(
                "Favoriler listelenemedi, bellek içi depolama okunuyor."
            )

    with _FAVORI_BELLEK_KILIT:
        liste = _FAVORI_BELLEK.get(liste_id, {})
        return sorted(liste.values(), key=lambda k: k.get("eklenmeTarihi") or "")


# Her alert kaydı bir server-side alert_id alır ve tüm liste_id'ler
# arasında tek bir global kayıt (alerts:all) tutulur ki /alerts/check
# tüm alertleri tek taramada gezebilsin.
ALERT_TURLERI = {
    "weather.temp_threshold",
    "weather.wind_gust_exceeded",
    "weather.rain_threshold",
    "weather.rain_started",
    "weather.rain_stopped",
    "weather.frost_risk",
    "weather.warning_issued",
}
ALERT_OLAY_BAZLI_TURLER = {
    "weather.rain_started",
    "weather.rain_stopped",
    "weather.warning_issued",
}
ALERT_MAX_KAYIT = int(os.getenv("APP_ALERT_MAX_KAYIT", "30"))
ALERT_TTL_SANIYE = int(os.getenv("APP_ALERT_TTL_SANIYE", str(90 * 24 * 3600)))
ALERT_WEBHOOK_TIMEOUT = float(os.getenv("APP_ALERT_WEBHOOK_TIMEOUT_SANIYE", "5"))
ALERT_WEBHOOK_RETRY_MAX = max(1, int(os.getenv("APP_ALERT_WEBHOOK_RETRY_MAX", "3")))
ALERT_WEBHOOK_RETRY_BACKOFF = max(
    0.0, float(os.getenv("APP_ALERT_WEBHOOK_RETRY_BACKOFF_SANIYE", "0.5"))
)
ALERT_WEBHOOK_SIGNING_SECRET = os.getenv("APP_ALERT_WEBHOOK_SIGNING_SECRET", "")
ALERT_WEBHOOK_MAX_RESPONSE_BYTES = int(
    os.getenv("APP_ALERT_WEBHOOK_MAX_RESPONSE_BYTES", str(1024 * 1024))
)
ALERT_WEBHOOK_ALLOWED_PORTS = {443}
MAX_WEBHOOK_URL_LENGTH = int(os.getenv("APP_MAX_WEBHOOK_URL_LENGTH", "2048"))
ALERT_YAGISLI_HADISE_KODLARI = {
    "HY", "Y", "KY", "KKY", "HKY", "K", "KYK", "YKY", "HHY",
    "HSY", "SY", "KSY", "MSY", "DY", "GSY", "KGSY", "KGY",
}
ALERT_DON_SEVIYE_SIRASI = {
    "Risk Yok": 0, "Bilinmiyor": 0, "Kırağı Riski": 1,
    "Hafif Don": 2, "Orta Don": 3, "Kuvvetli Don": 4, "Çok Kuvvetli Don": 5,
}


def _pydantic_govde(model_class: type[BaseModel]):
    if hata := _json_govde_dogrula():
        return None, hata
    try:
        return model_class.model_validate(request.get_json(silent=True)), None
    except ValidationError as exc:
        detay = [{"loc": hata["loc"], "msg": hata["msg"], "type": hata["type"]} for hata in exc.errors()]
        return None, (jsonify({"basarili": False, "hata": "Geçersiz istek gövdesi.", "detay": detay}), 400)


def _konum_dogrula(il: str | None, ilce: str | None = None):
    """`<il>` path parametresini ve `ilce` query parametresini
    KonumSorguModel ile doğrular (yalnızca harf/boşluk/tire/kesme
    işareti, 1-80 karakter). XSS/enjeksiyon karakterleri içeren ya da
    aralık dışı değerler için (None, None, (response, 400)) döner;
    geçerliyse (temizlenmiş_il, temizlenmiş_ilce, None) döner."""
    try:
        model = KonumSorguModel(il=(il or "").strip() or None, ilce=(ilce or "").strip() or None)
    except ValidationError as exc:
        detay = [{"loc": hata["loc"], "msg": hata["msg"], "type": hata["type"]} for hata in exc.errors()]
        return None, None, (
            jsonify({"basarili": False, "hata": "Geçersiz il/ilçe parametresi.", "detay": detay}),
            400,
        )
    return model.il, model.ilce, None


def _arama_dogrula(sorgu: str):
    """Serbest metin arama parametresini (`/ara?q=`) SerbestAramaModel
    ile doğrular (harf/rakam/boşluk/virgül/'/'/'-'/'.' , 1-150 karakter).
    Geçersizse (None, (response, 400)) döner, geçerliyse
    (temizlenmiş_sorgu, None) döner."""
    try:
        model = SerbestAramaModel(sorgu=sorgu)
    except ValidationError as exc:
        detay = [{"loc": hata["loc"], "msg": hata["msg"], "type": hata["type"]} for hata in exc.errors()]
        return None, (
            jsonify({"basarili": False, "hata": "Geçersiz arama metni.", "detay": detay}),
            400,
        )
    return model.sorgu, None


def _tarih_sorgu_dogrula(tarih: str | None):
    """`/sondurum/*` uç noktalarındaki `tarih` query parametresini
    TarihSorguModel ile doğrular (yalnızca `YYYY-MM-DD`, gerçek bir
    takvim tarihi). Geçersizse (None, (response, 400)) döner, geçerliyse
    (temizlenmiş_tarih, None) döner."""
    try:
        model = TarihSorguModel(tarih=(tarih or "").strip() or None)
    except ValidationError as exc:
        detay = [{"loc": hata["loc"], "msg": hata["msg"], "type": hata["type"]} for hata in exc.errors()]
        return None, (
            jsonify({"basarili": False, "hata": "Geçersiz tarih parametresi.", "detay": detay}),
            400,
        )
    return model.tarih, None

_ALERT_BELLEK: dict[str, dict] = {}
_ALERT_LISTE_INDEX: dict[str, set[str]] = defaultdict(set)
_ALERT_BELLEK_KILIT = threading.Lock()


class AlertHatasi(Exception):
    """Alert özelliğine özgü kullanıcı hataları (geçersiz tur, limit aşımı vb.)."""


def _webhook_url_ayristir(webhook_url: str) -> SplitResult:
    try:
        return parse_webhook_url(webhook_url, MAX_WEBHOOK_URL_LENGTH, ALERT_WEBHOOK_ALLOWED_PORTS)
    except AlertWebhookError as exc:
        raise AlertHatasi(str(exc)) from exc


def _webhook_guvenli_ipleri_getir(hostname: str, port: int) -> list[str]:
    try:
        return resolve_safe_ips(hostname, port)
    except AlertWebhookError as exc:
        raise AlertHatasi(str(exc)) from exc


def _webhook_hedefini_dogrula(webhook_url: str) -> SplitResult:
    try:
        return validate_webhook_target(webhook_url, MAX_WEBHOOK_URL_LENGTH, ALERT_WEBHOOK_ALLOWED_PORTS)
    except AlertWebhookError as exc:
        raise AlertHatasi(str(exc)) from exc


def _alert_redis_all_key(prefix: str) -> str:
    return f"{prefix}alerts:all"


def _alert_redis_liste_key(liste_id: str, prefix: str) -> str:
    return f"{prefix}alerts:liste:{liste_id}"


def _iso_now() -> str:
    return _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _alert_event_id(alert: dict, olcum: dict) -> str:
    return alert_event_id(alert, olcum)


def _alert_ekle(liste_id: str, govde: dict) -> dict:
    tur = govde.get("tur")
    il = govde.get("il")
    webhook_url = govde.get("webhookUrl")
    if tur not in ALERT_TURLERI:
        raise AlertHatasi(f"Geçersiz 'tur'. Seçenekler: {', '.join(sorted(ALERT_TURLERI))}")
    if not il or not isinstance(il, str):
        raise AlertHatasi("'il' zorunludur.")
    if not webhook_url or not isinstance(webhook_url, str):
        raise AlertHatasi("'webhookUrl' geçerli bir http(s) URL olmalıdır.")
    _webhook_url_ayristir(webhook_url)

    kayit = {
        "id": uuid.uuid4().hex[:12],
        "listeId": liste_id,
        "tur": tur,
        "il": il,
        "ilce": govde.get("ilce"),
        "webhookUrl": webhook_url,
        "esik": govde.get("esik"),
        "yon": govde.get("yon", "ustunde"),
        "sonDurum": None,
        "sonTetiklenme": None,
        "olusturmaTarihi": _iso_now(),
    }

    redis_musait, redis_client, redis_prefix, redis_hata_sinifi = _mgm_redis_durumu()
    if redis_musait:
        try:
            liste_key = _alert_redis_liste_key(liste_id, redis_prefix)
            if redis_client.scard(liste_key) >= ALERT_MAX_KAYIT:
                raise AlertHatasi(f"Bu listede en fazla {ALERT_MAX_KAYIT} alert olabilir.")
            all_key = _alert_redis_all_key(redis_prefix)
            redis_client.hset(all_key, kayit["id"], json.dumps(kayit, ensure_ascii=False))
            redis_client.sadd(liste_key, kayit["id"])
            redis_client.expire(liste_key, ALERT_TTL_SANIYE)
            return kayit
        except redis_hata_sinifi:
            logger.warning("Alert eklenemedi, bellek içi depolamaya düşülüyor.")

    with _ALERT_BELLEK_KILIT:
        if len(_ALERT_LISTE_INDEX[liste_id]) >= ALERT_MAX_KAYIT:
            raise AlertHatasi(f"Bu listede en fazla {ALERT_MAX_KAYIT} alert olabilir.")
        _ALERT_BELLEK[kayit["id"]] = kayit
        _ALERT_LISTE_INDEX[liste_id].add(kayit["id"])
    return kayit


def _alert_sil(liste_id: str, alert_id: str) -> bool:
    redis_musait, redis_client, redis_prefix, redis_hata_sinifi = _mgm_redis_durumu()
    if redis_musait:
        try:
            liste_key = _alert_redis_liste_key(liste_id, redis_prefix)
            all_key = _alert_redis_all_key(redis_prefix)
            silindi = redis_client.srem(liste_key, alert_id)
            if silindi:
                redis_client.hdel(all_key, alert_id)
            return bool(silindi)
        except redis_hata_sinifi:
            logger.warning("Alert silinemedi, bellek içi depolamaya düşülüyor.")

    with _ALERT_BELLEK_KILIT:
        if alert_id in _ALERT_LISTE_INDEX.get(liste_id, set()):
            _ALERT_LISTE_INDEX[liste_id].discard(alert_id)
            _ALERT_BELLEK.pop(alert_id, None)
            return True
    return False


def _alert_listele(liste_id: str) -> list[dict]:
    redis_musait, redis_client, redis_prefix, redis_hata_sinifi = _mgm_redis_durumu()
    if redis_musait:
        try:
            liste_key = _alert_redis_liste_key(liste_id, redis_prefix)
            all_key = _alert_redis_all_key(redis_prefix)
            id_ler = {i.decode() if isinstance(i, bytes) else i for i in redis_client.smembers(liste_key)}
            if not id_ler:
                return []
            ham = redis_client.hmget(all_key, list(id_ler))
            sonuc = [json.loads(d) for d in ham if d]
            return sorted(sonuc, key=lambda k: k.get("olusturmaTarihi") or "")
        except (redis_hata_sinifi, json.JSONDecodeError, TypeError):
            logger.warning("Alertler listelenemedi, bellek içi depolama okunuyor.")

    with _ALERT_BELLEK_KILIT:
        id_ler = _ALERT_LISTE_INDEX.get(liste_id, set())
        return sorted(
            (_ALERT_BELLEK[i] for i in id_ler if i in _ALERT_BELLEK),
            key=lambda k: k.get("olusturmaTarihi") or "",
        )


def _liste_verisini_temizle(liste_id: str, redis_client, prefix: str) -> None:
    """Bir liste_id'ye ait tüm favori ve alertleri siler (Redis + bellek).
    `redis_client` None ise yalnızca bellek temizlenir. Redis hataları çağırana
    bırakılır."""
    if redis_client is not None:
        liste_key = _alert_redis_liste_key(liste_id, prefix)
        alert_idler = list(redis_client.smembers(liste_key))
        if alert_idler:
            redis_client.hdel(_alert_redis_all_key(prefix), *alert_idler)
        redis_client.delete(liste_key, _favori_redis_key(liste_id, prefix))

    with _FAVORI_BELLEK_KILIT:
        _FAVORI_BELLEK.pop(liste_id, None)
    with _ALERT_BELLEK_KILIT:
        for alert_id in _ALERT_LISTE_INDEX.pop(liste_id, set()):
            _ALERT_BELLEK.pop(alert_id, None)


def _alert_tumunu_al() -> list[dict]:
    """/alerts/check taraması için tüm liste_id'lerdeki tüm alertleri döner."""
    redis_musait, redis_client, redis_prefix, redis_hata_sinifi = _mgm_redis_durumu()
    if redis_musait:
        try:
            all_key = _alert_redis_all_key(redis_prefix)
            ham = redis_client.hgetall(all_key)
            return [json.loads(d) for d in ham.values()]
        except (redis_hata_sinifi, json.JSONDecodeError, TypeError):
            logger.warning("Alertler alınamadı, bellek içi depolama okunuyor.")

    with _ALERT_BELLEK_KILIT:
        return list(_ALERT_BELLEK.values())


def _alert_kayit_guncelle(kayit: dict) -> None:
    """Değerlendirme sonrası sonDurum/sonTetiklenme kalıcı hale getirilir."""
    redis_musait, redis_client, redis_prefix, redis_hata_sinifi = _mgm_redis_durumu()
    if redis_musait:
        try:
            all_key = _alert_redis_all_key(redis_prefix)
            redis_client.hset(all_key, kayit["id"], json.dumps(kayit, ensure_ascii=False))
            return
        except redis_hata_sinifi:
            logger.warning("Alert güncellenemedi, bellek içi depolamaya düşülüyor.")

    with _ALERT_BELLEK_KILIT:
        if kayit["id"] in _ALERT_BELLEK:
            _ALERT_BELLEK[kayit["id"]] = kayit


def _alert_degerlendir(alert: dict) -> tuple[bool, dict]:
    """(tetiklendi_mi, yeni_olcum) döner. yeni_olcum her zaman geri
    verilir, olay bazlı türlerin bir sonraki karşılaştırması için
    çağıran taraf bunu alert["sonDurum"]'a yazıp kalıcı hale getirmeli.
    """
    tur = alert["tur"]
    il = alert["il"]
    ilce = alert.get("ilce")
    onceki = alert.get("sonDurum") or {}

    if tur == "weather.warning_issued":
        uyari = mgm.uyarilar(il=il, ilce=ilce)
        # Seviye de kimliğe girer: sarıdan turuncuya çıkan uyarı yeni sayılır
        kimlikler = sorted(f"{u['id']}:{u['seviye']}" for u in uyari["uyarilar"])
        olcum = {
            "aktifUyariVar": bool(kimlikler),
            "enYuksekSeviye": uyari["enYuksekSeviye"],
            "uyariIdleri": kimlikler,
        }
        # İlk kontrolde yalnızca mevcut durum kaydedilir
        yeniler = set(kimlikler) - set(onceki.get("uyariIdleri") or [])
        return bool(onceki) and bool(yeniler), olcum

    if tur == "weather.frost_risk":
        istasyon_id = _tahmin_istasyon_id_getir(il, ilce)
        risk = mgm.don_kiragi_riski(istasyon_id, il=il, ilce=ilce)
        seviye = risk.get("genelRiskSeviyesi")
        olcum = {"genelRiskSeviyesi": seviye}
        esik_seviye = alert.get("esik") or "Hafif Don"
        tetiklendi = ALERT_DON_SEVIYE_SIRASI.get(seviye, 0) >= ALERT_DON_SEVIYE_SIRASI.get(esik_seviye, 2)
        return tetiklendi, olcum

    _, enlem, boylam = _istasyon_ve_konum_getir(il, ilce)
    istasyon_id = _istasyon_id_getir(il, ilce)
    guncel = mgm.guncel_durum_yedekli(istasyon_id, enlem, boylam)

    if tur == "weather.temp_threshold":
        sicaklik = guncel.get("sicaklik")
        olcum = {"sicaklik": sicaklik}
        if sicaklik is None:
            return False, olcum
        esik = alert.get("esik")
        tetiklendi = sicaklik > esik if alert.get("yon") != "altinda" else sicaklik < esik
        return tetiklendi, olcum

    if tur == "weather.wind_gust_exceeded":
        ruzgar = guncel.get("ruzgarHizi")
        olcum = {"ruzgarHizi": ruzgar}
        if ruzgar is None:
            return False, olcum
        return ruzgar > (alert.get("esik") or 0), olcum

    if tur == "weather.rain_threshold":
        yagis = guncel.get("yagis")
        olcum = {"yagis": yagis}
        if yagis is None:
            return False, olcum
        return yagis > (alert.get("esik") or 0), olcum

    if tur in ("weather.rain_started", "weather.rain_stopped"):
        simdi_yagisli = guncel.get("durumKodu") in ALERT_YAGISLI_HADISE_KODLARI
        olcum = {"durumKodu": guncel.get("durumKodu"), "yagisli": simdi_yagisli}
        once_yagisli = onceki.get("yagisli")
        tetiklendi = False
        if once_yagisli is not None:
            if tur == "weather.rain_started":
                tetiklendi = not once_yagisli and simdi_yagisli
            else:
                tetiklendi = once_yagisli and not simdi_yagisli
        return tetiklendi, olcum

    return False, {}


def _alert_webhook_gonder(alert: dict, olcum: dict) -> bool:
    return send_webhook(
        alert,
        olcum,
        WebhookPayloadModel,
        MAX_WEBHOOK_URL_LENGTH,
        ALERT_WEBHOOK_ALLOWED_PORTS,
        ALERT_WEBHOOK_TIMEOUT,
        ALERT_WEBHOOK_RETRY_MAX,
        ALERT_WEBHOOK_RETRY_BACKOFF,
        ALERT_WEBHOOK_SIGNING_SECRET,
        ALERT_WEBHOOK_MAX_RESPONSE_BYTES,
        target_validator=_webhook_hedefini_dogrula,
    )


def _alert_kontrol_calistir() -> dict:
    """Tüm alertleri değerlendirir, tetiklenenlere webhook gönderir.
    /api/v1/alerts/check ve iç zamanlayıcı tarafından çağrılır."""
    sonuc = {"kontrolEdilen": 0, "tetiklenen": 0, "hataliWebhook": 0, "degerlendirilemeyen": 0}
    for alert in _alert_tumunu_al():
        sonuc["kontrolEdilen"] += 1
        # Tek bir bozuk kayıt diğer listelerin alertlerini durdurmamalı:
        # beklenmeyen hatalar da kayıt bazında yakalanır.
        try:
            _alert_isle(alert, sonuc)
        except MGMWeatherError as exc:
            sonuc["degerlendirilemeyen"] += 1
            logger.warning("Alert %s değerlendirilemedi: %s", alert.get("id"), exc)
        except Exception:
            sonuc["degerlendirilemeyen"] += 1
            logger.exception("Alert %s işlenirken beklenmeyen hata", alert.get("id"))
    return sonuc


def _alert_isle(alert: dict, sonuc: dict) -> None:
    """Tek bir alerti değerlendirir, gerekiyorsa webhook gönderir ve kaydeder."""
    tetiklendi, olcum = _alert_degerlendir(alert)

    if alert["tur"] in ALERT_OLAY_BAZLI_TURLER:
        alert["sonDurum"] = olcum

    if tetiklendi:
        sonuc["tetiklenen"] += 1
        alert["sonTetiklenme"] = _iso_now()
        if not _alert_webhook_gonder(alert, olcum):
            sonuc["hataliWebhook"] += 1

    _alert_kayit_guncelle(alert)


def _ic_zamanlayiciyi_baslat() -> None:
    if os.getenv("ENABLE_INTERNAL_SCHEDULER", "").strip().lower() not in {"1", "true", "yes", "on"}:
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
    except ImportError as exc:
        raise RuntimeError(
            "ENABLE_INTERNAL_SCHEDULER=true ama APScheduler kurulu değil. "
            "`pip install APScheduler` veya `pip install .[zamanlayici]` çalıştırın."
        ) from exc

    dakika = int(os.getenv("APP_SCHEDULER_INTERVAL_DAKIKA", "10"))
    zamanlayici = BackgroundScheduler(daemon=True)
    zamanlayici.add_job(_alert_kontrol_calistir, "interval", minutes=dakika)
    zamanlayici.start()
    logger.info("İç zamanlayıcı başlatıldı (%d dakikada bir alert kontrolü).", dakika)


def _hata_yanit(exc: Exception, kod: int = 502):
    return jsonify({"basarili": False, "hata": str(exc)}), kod


def _hava_durumu_akilli_guvenli(sorgu: str) -> dict:
    """/toplu ve /favoriler/<liste_id> tarafından paylaşılır: serbest
    metin sorguyu çözüp hava durumunu döner, hata durumunda kısmi
    başarısızlığa tolerans için exception'ı yakalayıp sonuç sözlüğüne
    gömer (üst çağrı 200 dönmeye devam eder)."""
    sorgu = sorgu.strip()
    try:
        veri = mgm.hava_durumu_akilli(sorgu)
        return {"sorgu": sorgu, "basarili": True, "veri": veri}
    except MGMWeatherError as exc:
        return {"sorgu": sorgu, "basarili": False, "hata": str(exc)}


def _istasyon_id_getir(il: str, ilce: str | None) -> int | str:
    istasyon = mgm.ilce_istasyonu(il, ilce)
    istasyon_id = istasyon.get("istasyonId") or istasyon.get("merkezId")
    if istasyon_id is None:
        raise MGMWeatherError(f"'{il}' için geçerli istasyon kimliği bulunamadı.")
    return istasyon_id


def _tahmin_istasyon_id_getir(il: str, ilce: str | None) -> int | str:
    """Günlük tahmin istasyonu anlık durum istasyonundan farklı olabilir."""
    istasyon_id = mgm.tahmin_istasyon_id(mgm.ilce_istasyonu(il, ilce))
    if istasyon_id is None:
        raise MGMWeatherError(f"'{il}' için geçerli istasyon kimliği bulunamadı.")
    return istasyon_id


def _istasyon_ve_konum_getir(
    il: str, ilce: str | None
) -> tuple[int | str, float | None, float | None]:
    """
    _istasyon_id_getir'e ek olarak enlem/boylam da döner
    fallback'i (guncel_durum_yedekli) için gerekli.
    """
    istasyon = mgm.ilce_istasyonu(il, ilce)
    istasyon_id = istasyon.get("istasyonId") or istasyon.get("merkezId")
    if istasyon_id is None:
        raise MGMWeatherError(f"'{il}' için geçerli istasyon kimliği bulunamadı.")
    enlem = istasyon.get("enlem") or istasyon.get("lat")
    boylam = istasyon.get("boylam") or istasyon.get("lon")
    return istasyon_id, enlem, boylam


@app.before_request
def istek_zamanlayici():
    g.metrik_baslangic = time.monotonic()
    gelen_id = request.headers.get("X-Request-ID", "")
    g.request_id = gelen_id if _REQUEST_ID_DESENI.match(gelen_id) else uuid.uuid4().hex[:16]


def _istemci_ip() -> str:
    RATE_LIMITER.trusted_proxy_networks = TRUSTED_PROXY_NETWORKS
    return RATE_LIMITER.client_ip()


def _rota_rate_limit_ayari(method: str, path: str) -> tuple[str, int] | None:
    return route_limit_setting(method, path, ROUTE_RATE_LIMITS)


def _tarih_araligi_dogrula():
    return validate_date_range(MAX_DATE_RANGE_DAYS)


@app.before_request
def istek_sinirlarini_kontrol_et():
    if hata := validate_json_body(MAX_JSON_BODY_BYTES):
        return hata
    return _tarih_araligi_dogrula()


@app.before_request
def rate_limit():
    if request.method == "OPTIONS":
        return None
    if request.path in {"/health", "/health/kaynaklar", "/docs", "/openapi.yaml", "/metrics"}:
        return None

    ip = _istemci_ip()
    window_seconds = max(1, RATE_LIMIT_WINDOW)
    rota_ayari = _rota_rate_limit_ayari(request.method, request.path)
    if rota_ayari is not None:
        kapsam, limit = rota_ayari
        if kapsam == "map-geojson":
            limit = MAP_GEOJSON_RATE_LIMIT_MAX
    else:
        limit = RATE_LIMIT_MAX
        kapsam = "genel"

    izin_verildi, kalan, reset_epoch = _rate_limit_kontrol(
        ip, kapsam, limit, window_seconds
    )
    g.rl_limit = limit
    g.rl_remaining = kalan
    g.rl_reset_epoch = reset_epoch

    if not izin_verildi:
        RATE_LIMIT_RED_SAYAC.inc()
        retry_after = max(1, reset_epoch - int(time.time()))
        response = jsonify({
            "basarili": False,
            "hata": "Çok fazla istek gönderdiniz. Lütfen birkaç saniye sonra tekrar deneyin.",
        })
        response.status_code = 429
        response.headers["Retry-After"] = str(retry_after)
        return response


@app.after_request
def guvenlik_ve_cors_headerlari(response):
    if not response.direct_passthrough and len(response.get_data()) > MAX_RESPONSE_BYTES:
        response = jsonify(
            {
                "basarili": False,
                "hata": f"Yanıt gövdesi en fazla {MAX_RESPONSE_BYTES} byte olabilir.",
            }
        )
        response.status_code = 413
    origin = _cors_origin_belirle()
    if origin:
        response.headers["Access-Control-Allow-Origin"] = origin
        if CORS_ORIGIN_WHITELIST is not None:
            # Whitelist modunda aynı path farklı Origin'lere farklı yanıt
            # header'ı üretiyor; paylaşımlı HTTP cache'lerin (ve ETag'li
            # yanıtlarımızın) bunu origin bazında ayırt etmesi gerekir.
            response.headers["Vary"] = "Origin"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none';"
    if request_id := getattr(g, "request_id", None):
        response.headers["X-Request-ID"] = request_id

    if hasattr(g, "rl_limit"):
        response.headers["X-RateLimit-Limit"] = str(g.rl_limit)
        response.headers["X-RateLimit-Remaining"] = str(g.rl_remaining)
        response.headers["X-RateLimit-Reset"] = str(g.rl_reset_epoch)
    return response


@app.after_request
def metrik_kaydet(response):
    endpoint = request.endpoint or "eslesmedi"  # 404 gibi durumlarda route yok
    HTTP_ISTEK_SAYAC.labels(
        method=request.method, endpoint=endpoint, status=response.status_code
    ).inc()
    baslangic = getattr(g, "metrik_baslangic", None)
    if baslangic is not None:
        HTTP_ISTEK_SURESI.labels(method=request.method, endpoint=endpoint).observe(
            time.monotonic() - baslangic
        )
    return response


# /health her zaman taze olmalı, /metrics her scrape'te değişir: bu
# ikisinde ETag hesaplamak yalnızca gereksiz CPU/bellek maliyeti
_ETAG_HARIC_YOLLAR = {"/health", "/health/kaynaklar", "/metrics"}


@app.after_request
def etag_ve_conditional_get(response):
    """
    GET isteklerinde yanıt gövdesinden bir ETag üretir; isteğin
    If-None-Match header'ı eşleşiyorsa gövdeyi tekrar göndermeden
    304 Not Modified döner (tekrarlanan sorgularda bant genişliği
    tasarrufu, örn. aynı il için art arda /hava-durumu isteği).
    Yalnızca başarılı (200), akışsız GET yanıtlarına uygulanır; bu
    fonksiyon `metrik_kaydet`'ten ÖNCE çalışacak şekilde EN SONA
    kaydedilmiştir (Flask after_request'leri kayıt sırasının tersinde
    çalışır), böylece Prometheus metrikleri 304'ü de doğru sayar.
    """
    if (
        request.method == "GET"
        and response.status_code == 200
        and not response.direct_passthrough
        and request.path not in _ETAG_HARIC_YOLLAR
    ):
        response.add_etag()
        response.make_conditional(request)
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


@app.get("/metrics")
def metrics():
    CIRCUIT_BREAKER_DURUM_GAUGE.set(
        {"kapali": 0, "yari-acik": 1, "acik": 2}.get(
            mgm.circuit_breaker_saglik_ozeti()["durum"], -1
        )
    )
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)


@app.get("/openapi.yaml")
def openapi_spec():
    with open(os.path.join(_BASE_DIR, "openapi.yaml"), encoding="utf-8") as f:
        return Response(f.read(), mimetype="application/yaml")


@app.get("/docs")
def docs():
    # Swagger UI'ı CDN'den yükleyen minimal bir HTML sayfası. Yeni bir
    # Python bağımlılığı (flask-smorest, apispec vb.) eklemeden, elle
    # yazılmış openapi.yaml'i görselleştirir.
    html = """<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="utf-8" />
  <title>Hava Durumu API Dokümantasyon</title>
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/swagger-ui/5.17.14/swagger-ui.min.css" />
  <style>body { margin: 0; }</style>
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/swagger-ui/5.17.14/swagger-ui-bundle.min.js"></script>
  <script>
    window.onload = () => {
      window.ui = SwaggerUIBundle({
        url: "/openapi.yaml",
        dom_id: "#swagger-ui",
        presets: [SwaggerUIBundle.presets.apis],
      });
    };
  </script>
</body>
</html>"""
    return Response(html, mimetype="text/html")


@app.get("/iller")
def iller():
    return jsonify({"basarili": True, "veri": turkiye_illeri()})


@app.get("/ilceler/<il>")
def ilceler(il: str):
    il, _, hata = _konum_dogrula(il)
    if hata:
        return hata
    try:
        return jsonify({"basarili": True, "veri": mgm.ilceler(il)})
    except MGMYerBulunamadiError as exc:
        return _hata_yanit(exc, 404)
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 502)


@app.get("/ara")
def ara():
    sorgu_ham = request.args.get("q", "").strip()
    if not sorgu_ham:
        return jsonify({"basarili": False, "hata": "'q' parametresi zorunludur."}), 400
    sorgu, hata = _arama_dogrula(sorgu_ham)
    if hata:
        return hata
    try:
        veri = mgm.hava_durumu_akilli(sorgu)
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 404)


@app.get("/uyarilar")
def uyarilar():
    il, ilce, hata = _konum_dogrula(request.args.get("il"), request.args.get("ilce"))
    if hata:
        return hata
    if ilce and not il:
        return jsonify({"basarili": False, "hata": "'ilce' için 'il' de verilmelidir."}), 400
    try:
        return jsonify({"basarili": True, "veri": mgm.uyarilar(il, ilce)})
    except MGMYerBulunamadiError as exc:
        return _hata_yanit(exc, 404)
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 502)


@app.get("/konum")
def konum():
    lat_str = request.args.get("lat")
    lon_str = request.args.get("lon")
    if not lat_str or not lon_str:
        return jsonify(
            {"basarili": False, "hata": "'lat' ve 'lon' parametreleri zorunludur."}
        ), 400
    try:
        enlem = float(lat_str)
        boylam = float(lon_str)
    except ValueError:
        return jsonify(
            {"basarili": False, "hata": "'lat' ve 'lon' geçerli birer sayı olmalıdır."}
        ), 400
    if not (-90 <= enlem <= 90) or not (-180 <= boylam <= 180):
        return jsonify(
            {"basarili": False, "hata": "'lat' -90..90, 'lon' -180..180 aralığında olmalıdır."}
        ), 400
    try:
        veri = mgm.hava_durumu_konum(enlem, boylam)
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 502)


@app.post("/toplu")
def toplu():
    """
    Tek istekte birden çok yer için hava durumu. Her sorgu, /ara ile
    aynı akıllı çözümleyiciyi kullanır, yani "istanbul", "kadikoy/istanbul",
    "maslak itü" gibi serbest metinler burada da geçerlidir.

    Kısmi başarısızlığa toleranslıdır: bir sorgu çözülemese bile diğerleri
    etkilenmez. Yanıt her zaman 200 döner (batch'in kendisi işlendi),
    her öğe kendi basarili/hata durumunu taşır. Sonuç dizisi, istek
    sırasıyla birebir aynı sırada döner

    Batch boyutu TOPLU_MAX_SORGU ile sınırlıdır: aksi halde tek bir
    isteğe çok sayıda sorgu sıkıştırmak, rate limit'i fiilen bypass
    etmenin bir yolu olurdu
    """
    model, hata = _pydantic_govde(TopluGovdeModel)
    if hata:
        return hata
    sorgular = model.sorgular
    if len(sorgular) > TOPLU_MAX_SORGU:
        return jsonify(
            {
                "basarili": False,
                "hata": f"En fazla {TOPLU_MAX_SORGU} sorgu gönderebilirsiniz "
                f"(gönderilen: {len(sorgular)}).",
            }
        ), 400

    # Paylaşılan _TOPLU_HAVUZ kullanılır (bkz. modül seviyesi tanım):
    # N adet sorgunun toplam gecikmesi, sıralı toplam yerine en yavaş
    # tekil sorgu süresine indirgenir, her istekte yeni havuz açma
    # maliyeti olmadan.
    sonuclar = list(_TOPLU_HAVUZ.map(_hava_durumu_akilli_guvenli, sorgular))

    return jsonify({"basarili": True, "veri": sonuclar})


@app.post("/favoriler")
def favori_liste_olustur():
    body = request.get_json(silent=True) if request.is_json else {}
    if isinstance(body, dict) and "sorgu" in body:
        model, hata = _pydantic_govde(FavoriListeEkleModel)
        if hata:
            return hata
        liste_id = model.listeId
        if hata := _liste_id_dogrula(liste_id):
            return hata
        if hata := _liste_yetki_dogrula(liste_id, "manage"):
            return hata
        try:
            kayit = _favori_ekle(liste_id, model.sorgu)
        except FavoriHatasi as exc:
            return jsonify({"basarili": False, "hata": str(exc)}), 400
        return jsonify({"basarili": True, "veri": kayit})
    model, hata = _pydantic_govde(ListeOlusturModel)
    if hata:
        return hata
    try:
        yetkiler = _liste_yetki_olustur(model.listeId)
    except FavoriHatasi as exc:
        return jsonify({"basarili": False, "hata": str(exc)}), 400
    return jsonify({"basarili": True, "veri": yetkiler}), 201


@app.post("/favoriler/<liste_id>")
def favori_ekle(liste_id: str):
    """Bir favoriye sorgu ekler/günceller, bkz. modül docstring'i."""
    if hata := _liste_id_dogrula(liste_id):
        return hata
    if hata := _liste_yetki_dogrula(liste_id, "manage"):
        return hata
    model, hata = _pydantic_govde(FavoriGovdeModel)
    if hata:
        return hata
    try:
        kayit = _favori_ekle(liste_id, model.sorgu)
    except FavoriHatasi as exc:
        return jsonify({"basarili": False, "hata": str(exc)}), 400
    return jsonify({"basarili": True, "veri": kayit})


@app.delete("/favoriler/<liste_id>")
def favori_sil(liste_id: str):
    """Bir favoriden sorgu siler, bkz. modül docstring'i."""
    if hata := _liste_id_dogrula(liste_id):
        return hata
    if hata := _liste_yetki_dogrula(liste_id, "manage"):
        return hata
    model, hata = _pydantic_govde(FavoriGovdeModel)
    if hata:
        return hata
    silindi = _favori_sil(liste_id, model.sorgu)
    if not silindi:
        return jsonify(
            {"basarili": False, "hata": "Bu sorgu listede bulunamadı."}
        ), 404
    return jsonify({"basarili": True})


@app.get("/favoriler/<liste_id>/liste")
def favori_liste_goster(liste_id: str):
    """Hava durumu çekmeden yalnızca kayıtlı sorguları döner (hafif)."""
    if hata := _liste_id_dogrula(liste_id):
        return hata
    if hata := _liste_yetki_dogrula(liste_id, "read"):
        return hata
    return jsonify({"basarili": True, "veri": _favori_listele(liste_id)})


@app.get("/favoriler/<liste_id>")
def favori_hava_durumu(liste_id: str):
    """
    Listedeki tüm sorgular için hava durumunu tek istekte döner (/toplu
    ile aynı akıllı çözümleyici + paralel yürütme, kısmi başarısızlığa
    toleranslı).
    """
    if hata := _liste_id_dogrula(liste_id):
        return hata
    if hata := _liste_yetki_dogrula(liste_id, "read"):
        return hata
    kayitlar = _favori_listele(liste_id)
    if not kayitlar:
        return jsonify({"basarili": True, "veri": []})

    sorgular = [k["sorgu"] for k in kayitlar]
    sonuclar = list(_TOPLU_HAVUZ.map(_hava_durumu_akilli_guvenli, sorgular))

    return jsonify({"basarili": True, "veri": sonuclar})


@app.post("/alerts/<liste_id>")
def alert_ekle(liste_id: str):
    """Bir alert kaydı ekler, bkz. modül docstring'i."""
    if hata := _liste_id_dogrula(liste_id):
        return hata
    if hata := _liste_yetki_dogrula(liste_id, "manage"):
        return hata
    model, hata = _pydantic_govde(AlertGovdeModel)
    if hata:
        return hata
    try:
        kayit = _alert_ekle(liste_id, model.model_dump(exclude_none=True))
    except AlertHatasi as exc:
        return jsonify({"basarili": False, "hata": str(exc)}), 400
    return jsonify({"basarili": True, "veri": kayit})


@app.delete("/alerts/<liste_id>/<alert_id>")
def alert_sil(liste_id: str, alert_id: str):
    """Bir alert kaydını siler."""
    if hata := _liste_id_dogrula(liste_id):
        return hata
    if hata := _liste_yetki_dogrula(liste_id, "manage"):
        return hata
    silindi = _alert_sil(liste_id, alert_id)
    if not silindi:
        return jsonify({"basarili": False, "hata": "Bu alert bulunamadı."}), 404
    return jsonify({"basarili": True})


@app.get("/alerts/<liste_id>")
def alert_liste_goster(liste_id: str):
    """Listedeki tüm alert kayıtlarını döner."""
    if hata := _liste_id_dogrula(liste_id):
        return hata
    if hata := _liste_yetki_dogrula(liste_id, "read"):
        return hata
    return jsonify({"basarili": True, "veri": _alert_listele(liste_id)})


@app.post("/api/v1/alerts/check")
def alert_kontrol():
    """
    Kayıtlı tüm alertleri değerlendirir, tetiklenenler için webhook
    gönderir. Authorization: Bearer <CRON_SECRET> ile korunur. Sunucu
    içinde otomatik bir zamanlayıcı YOKTUR, bu uç nokta dışarıdan
    (GitHub Actions cron, crontab vb.) periyodik çağrılmalıdır.
    """
    cron_secret = os.getenv("CRON_SECRET") or os.getenv("APP_CRON_SECRET")
    if not cron_secret:
        return jsonify(
            {"basarili": False, "hata": "CRON_SECRET tanımlı değil, bu uç nokta devre dışı."}
        ), 503
    auth = request.headers.get("Authorization", "")
    if auth != f"Bearer {cron_secret}":
        return jsonify({"basarili": False, "hata": "Yetkisiz."}), 401
    sonuc = _alert_kontrol_calistir()
    return jsonify({"basarili": True, "veri": sonuc})


@app.get("/istasyonlar/<il>")
def istasyonlar(il: str):
    il, _, hata = _konum_dogrula(il)
    if hata:
        return hata
    try:
        return jsonify({"basarili": True, "veri": mgm.il_istasyonlari(il)})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 404)


@app.get("/health")
def health():
    devre_durumu = mgm.circuit_breaker_saglik_ozeti()["durum"]

    deep = request.args.get("deep", "").strip().lower() in {"1", "true", "yes", "on"}
    if not deep:
        return jsonify(
            {
                "basarili": True,
                "durum": "ok",
                "servis": "hava-durumu",
                "mgm": "skip",
                "redis": "skip",
                "circuit_breaker": devre_durumu,
            }
        )

    redis_durum = mgm.redis_saglik_ozeti()
    if redis_durum["durum"] == "hata":
        return (
            jsonify(
                {
                    "basarili": False,
                    "durum": "degraded",
                    "servis": "hava-durumu",
                    "mgm": "skip",
                    "redis": "hata",
                    "circuit_breaker": devre_durumu,
                    "hata": redis_durum["hata"],
                }
            ),
            503,
        )

    try:
        mgm.il_istasyonlari("Ankara")
        return jsonify(
            {
                "basarili": True,
                "durum": "ok",
                "servis": "hava-durumu",
                "mgm": "ok",
                "redis": redis_durum["durum"],
                "circuit_breaker": mgm.circuit_breaker_saglik_ozeti()["durum"],
            }
        )
    except MGMWeatherError as exc:
        return (
            jsonify(
                {
                    "basarili": False,
                    "durum": "degraded",
                    "servis": "hava-durumu",
                    "mgm": "hata",
                    "redis": redis_durum["durum"],
                    "circuit_breaker": mgm.circuit_breaker_saglik_ozeti()["durum"],
                    "hata": str(exc),
                }
            ),
            503,
        )


@app.get("/health/kaynaklar")
def health_kaynaklar():
    """Dış kaynakların (MGM, Open-Meteo, İBB, ...) pasif sağlık özeti.

    Bilgilendirme amaçlıdır: her zaman 200 döner ve yük dengeleyici/orkestratör
    probu olarak kullanılmamalı. Probe için `/health` kullanılır
    """
    kaynaklar = mgm.kaynak_saglik_ozeti()
    hatali = sorted(ad for ad, kaynak in kaynaklar.items() if kaynak["durum"] == "hata")
    return jsonify(
        {
            "basarili": True,
            "durum": "degraded" if hatali else "ok",
            "servis": "hava-durumu",
            "hatali_kaynaklar": hatali,
            "kaynaklar": kaynaklar,
        }
    )


@app.get("/guncel/<il>")
def guncel(il: str):
    il, ilce, hata = _konum_dogrula(il, request.args.get("ilce"))
    if hata:
        return hata
    try:
        istasyon_id, enlem, boylam = _istasyon_ve_konum_getir(il, ilce)
        veri = mgm.guncel_durum_yedekli(istasyon_id, enlem, boylam)
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 404)


@app.get("/tahmin/<il>")
def tahmin(il: str):
    il, ilce, hata = _konum_dogrula(il, request.args.get("ilce"))
    if hata:
        return hata
    try:
        istasyon_id = _tahmin_istasyon_id_getir(il, ilce)
        veri = mgm.gunluk_tahmin(istasyon_id)
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 404)


@app.get("/saatlik/<il>")
def saatlik(il: str):
    il, ilce, hata = _konum_dogrula(il, request.args.get("ilce"))
    if hata:
        return hata
    try:
        istasyon_id = mgm.saatlik_istasyon_id(mgm.ilce_istasyonu(il, ilce))
        veri = mgm.saatlik_tahmin(istasyon_id)
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 404)


@app.get("/hava-durumu/<il>")
def hava_durumu(il: str):
    il, ilce, hata = _konum_dogrula(il, request.args.get("ilce"))
    if hata:
        return hata
    try:
        veri = mgm.hava_durumu(il, ilce)
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 404)


@app.get("/hava-kalitesi/<il>")
def hava_kalitesi(il: str):
    il, ilce, hata = _konum_dogrula(il, request.args.get("ilce"))
    if hata:
        return hata
    try:
        _, enlem, boylam = _istasyon_ve_konum_getir(il, ilce)
        if enlem is None or boylam is None:
            raise MGMWeatherError(
                f"'{il}' için konum (enlem/boylam) bilgisi bulunamadı, "
                "hava kalitesi koordinat gerektirir."
            )
        veri = mgm.hava_kalitesi(float(enlem), float(boylam))
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 404)


@app.get("/gun-ay-bilgisi/<il>")
def gun_ay_bilgisi(il: str):
    il, ilce, hata = _konum_dogrula(il, request.args.get("ilce"))
    if hata:
        return hata
    try:
        _, enlem, boylam = _istasyon_ve_konum_getir(il, ilce)
        if enlem is None or boylam is None:
            raise MGMWeatherError(
                f"'{il}' için konum (enlem/boylam) bilgisi bulunamadı, "
                "gün doğumu/batımı koordinat gerektirir."
            )
        veri: dict = {}
        veri.update(mgm.gun_dogumu_batimi(float(enlem), float(boylam)))
        veri["ayEvresi"] = mgm.ay_evresi()
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 404)


@app.get("/sondurum/en-dusuk-sicakliklar")
def sondurum_en_dusuk():
    tarih, hata = _tarih_sorgu_dogrula(request.args.get("tarih"))
    if hata:
        return hata
    try:
        veri = mgm.en_dusuk_sicakliklar(tarih)
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 502)


@app.get("/sondurum/en-yuksek-sicakliklar")
def sondurum_en_yuksek():
    tarih, hata = _tarih_sorgu_dogrula(request.args.get("tarih"))
    if hata:
        return hata
    try:
        veri = mgm.en_yuksek_sicakliklar(tarih)
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 502)


@app.get("/sondurum/toplam-yagis")
def sondurum_toplam_yagis():
    tarih, hata = _tarih_sorgu_dogrula(request.args.get("tarih"))
    if hata:
        return hata
    try:
        veri = mgm.toplam_yagislar(tarih)
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 502)


@app.get("/sondurum/kar-kalinliklari")
def sondurum_kar():
    try:
        veri = mgm.kar_kalinliklari()
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 502)


@app.get("/sondurum/son-gozlemler")
def sondurum_son_gozlemler():
    try:
        veri = mgm.son_gozlemler()
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 502)


@app.get("/polen/<il>")
def polen(il: str):
    """
    Anlık polen/alerji indeksi (çimen, huş, kızılağaç, pelin otu, zeytin,
    ambrosia). Open-Meteo Air Quality API (CAMS Avrupa) üzerinden.
    yalnızca ilgili türün sezonunda ve modelin kapsadığı konumlarda veri
    döner, aksi halde `seviye: "Veri Yok"` ile işaretlenir.
    """
    il, ilce, hata = _konum_dogrula(il, request.args.get("ilce"))
    if hata:
        return hata
    try:
        _, enlem, boylam = _istasyon_ve_konum_getir(il, ilce)
        if enlem is None or boylam is None:
            raise MGMWeatherError(
                f"'{il}' için konum (enlem/boylam) bilgisi bulunamadı, "
                "polen indeksi koordinat gerektirir."
            )
        veri = mgm.polen_indeksi(float(enlem), float(boylam))
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 404)


@app.get("/deniz/<il>")
def deniz(il: str):
    """
    Anlık deniz suyu sıcaklığı + dalga durumu (yükseklik, periyot, yön).
    Sıcaklık öncelikle MGM Piri Reis istasyon verisinden, kapsam
    dışı/başarısız olursa Open-Meteo Marine API'sinden. Dalga verisi
    her zaman Open-Meteo'dan gelir. Varsayılan olarak il/ilçenin
    istasyon koordinatı kullanılır. Kıyı ilçeleri için daha isabetlidir.
    Kıyıya daha yakın özel bir koordinat vermek için ?lat=&lon= geçilebilir
    (karasal bir il merkezi yerine, örn. bir plaj/koy koordinatı).
    """
    il, ilce, hata = _konum_dogrula(il, request.args.get("ilce"))
    if hata:
        return hata
    lat_str = request.args.get("lat")
    lon_str = request.args.get("lon")
    try:
        if lat_str and lon_str:
            try:
                enlem = float(lat_str)
                boylam = float(lon_str)
            except ValueError:
                return jsonify(
                    {"basarili": False, "hata": "'lat' ve 'lon' geçerli birer sayı olmalıdır."}
                ), 400
            if not (-90 <= enlem <= 90) or not (-180 <= boylam <= 180):
                return jsonify(
                    {"basarili": False, "hata": "'lat' -90..90, 'lon' -180..180 aralığında olmalıdır."}
                ), 400
        else:
            _, enlem, boylam = _istasyon_ve_konum_getir(il, ilce)
            if enlem is None or boylam is None:
                raise MGMWeatherError(
                    f"'{il}' için konum (enlem/boylam) bilgisi bulunamadı, "
                    "deniz durumu koordinat gerektirir."
                )
        veri = mgm.deniz_durumu(float(enlem), float(boylam))
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 404)


@app.get("/map/geojson")
def map_geojson():
    """
    İl sınırları GeoJSON'u + MGM son durum sıcaklıklarını tek bir
    FeatureCollection'da birleştirip döner. Doğrudan Leaflet/Mapbox gibi
    harita kütüphanelerine beslenebilir
    """
    try:
        veri = mgm.harita_geojson()
        return jsonify(veri)
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 502)


@app.get("/don-uyarisi/<il>")
def don_uyarisi(il: str):
    """
    Tarımsal don/kırağı riski (5 günlük tahmin, sezgisel sınıflandırma).
    MGM'nin resmi bir don uyarı ürünü DEĞİLDİR. Bkz. mgm.don_kiragi_riski
    docstring'i.
    """
    il, ilce, hata = _konum_dogrula(il, request.args.get("ilce"))
    if hata:
        return hata
    try:
        istasyon_id = _tahmin_istasyon_id_getir(il, ilce)
        veri = mgm.don_kiragi_riski(istasyon_id, il=il, ilce=ilce)
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 404)


@app.get("/akilli-ozet/<il>")
def akilli_ozet(il: str):
    """
    Akıllı Özetleme (NLP): güncel durum + 5 günlük tahmini kural tabanlı
    doğal dil üretimiyle tek bir Türkçe özet paragrafına, kısa öne çıkan
    noktalara ve uyarılara çevirir
    """
    il, ilce, hata = _konum_dogrula(il, request.args.get("ilce"))
    if hata:
        return hata
    try:
        veri = mgm.akilli_ozet(il, ilce)
        return jsonify({"basarili": True, "veri": veri})
    except MGMWeatherError as exc:
        return _hata_yanit(exc, 404)


@app.errorhandler(404)
def not_found(_exc):
    return jsonify({"basarili": False, "hata": "Uç nokta bulunamadı."}), 404


if __name__ == "__main__":  # pragma: no cover - gerçek sunucu başlatma, entegrasyon testleri kapsamı dışında
    host = os.getenv("APP_HOST", "127.0.0.1")
    port = int(os.getenv("APP_PORT", "5000"))
    server = os.getenv("APP_SERVER", "waitress").strip().lower()

    _ic_zamanlayiciyi_baslat()

    if server == "waitress":
        try:
            from waitress import serve
        except ImportError as exc:
            raise RuntimeError(
                "Waitress kurulu değil. `pip install -r requirements.txt` çalıştırın "
                "veya geçici olarak `APP_SERVER=flask` ile başlatın."
            ) from exc
        serve(app, host=host, port=port, **_waitress_ayarlari())
    elif server == "flask":
        debug = os.getenv("FLASK_DEBUG", "1").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        app.run(host=host, port=port, debug=debug)
    else:
        raise RuntimeError(
            f"Geçersiz APP_SERVER değeri: '{server}'. Geçerli değerler: waitress, flask."
        )
