import datetime as _dt
import json
import threading
import time
import unittest
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

import requests

from mgm_client import (
    CACHE_SONUC_SAYAC,
    MGMCircuitOpenError,
    MGMWeather,
    MGMWeatherError,
    MGMYerBulunamadiError,
    _tr_normalize,
    turkiye_illeri,
)


class _DummyResponse:
    def __init__(self, payload):
        self.status_code = 200
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class _CountingSession:
    def __init__(self, payload):
        self.calls = 0
        self.payload = payload

    def get(self, url, **kwargs):
        self.calls += 1
        return _DummyResponse(self.payload)


def _gunluk_tahmin_yaniti(ilk_gun: str, gun0: bool = True) -> list[dict[str, Any]]:
    """tahminler/gunluk yanıtı. `ilk_gun`, Gun1'in tarihidir (yarın)."""
    kayit: dict[str, Any] = {"istNo": 90601}
    for gun in range(0 if gun0 else 1, 6):
        tarih = _dt.date.fromisoformat(ilk_gun) + _dt.timedelta(days=gun - 1)
        kayit |= {
            f"tarihGun{gun}": f"{tarih}T00:00:00.000Z",
            f"enDusukGun{gun}": gun,
            f"enYuksekGun{gun}": 10 + gun,
            f"enDusukNemGun{gun}": 40,
            f"enYuksekNemGun{gun}": -9999,
            f"hadiseGun{gun}": "PB",
            f"ruzgarHizGun{gun}": 9,
            f"ruzgarYonGun{gun}": 28,
        }
    return [kayit]


class TestMGMClientUnit(unittest.TestCase):
    def test_tr_normalize_ascii_cevirir(self):
        self.assertEqual(_tr_normalize("İstanbul"), "istanbul")
        self.assertEqual(_tr_normalize(" Üsküdar "), "uskudar")

    def test_turkiye_illeri_81_il_plaka_kodu_sirali(self):
        illeri = turkiye_illeri()
        self.assertEqual(len(illeri), 81)
        plaka_kodlari = [kayit["plakaKodu"] for kayit in illeri]
        self.assertEqual(plaka_kodlari, list(range(1, 82)))
        self.assertEqual(illeri[0]["il"], "Adana")
        self.assertEqual(illeri[33]["il"], "İstanbul")

    def test_turkiye_illeri_kopya_doner(self):
        ilk = turkiye_illeri()
        ilk[0]["il"] = "DEĞİŞTİRİLDİ"
        ikinci = turkiye_illeri()
        self.assertEqual(ikinci[0]["il"], "Adana")

    def test_retry_ayarlari_sessiona_uygulanir(self):
        client = MGMWeather(timeout=7, retry_total=4, retry_backoff=0.5)
        https_adapter = client.session.adapters["https://"]
        retries = https_adapter.max_retries

        self.assertEqual(retries.total, 4)
        self.assertEqual(retries.connect, 4)
        self.assertEqual(retries.read, 4)
        self.assertEqual(retries.status, 4)
        self.assertEqual(retries.backoff_factor, 0.5)

    def test_cache_aktifken_ayni_istek_tek_kez_yapilir(self):
        payload = [{"istasyonId": 1}]
        client = MGMWeather(cache_ttl_seconds=60)
        fake_session = _CountingSession(payload)
        client.session = fake_session

        ilk = client._get("merkezler", {"il": "ankara"})
        ikinci = client._get("merkezler", {"il": "ankara"})

        self.assertEqual(fake_session.calls, 1)
        self.assertEqual(ilk, payload)
        self.assertEqual(ikinci, payload)

    def test_cache_kapaliyken_istek_tekrarlanir(self):
        payload = [{"istasyonId": 1}]
        client = MGMWeather(cache_ttl_seconds=0)
        fake_session = _CountingSession(payload)
        client.session = fake_session

        client._get("merkezler", {"il": "ankara"})
        client._get("merkezler", {"il": "ankara"})

        self.assertEqual(fake_session.calls, 2)

    def test_cache_key_kullanici_girdisini_normalize_eder(self):
        client = MGMWeather()

        anahtarlar = [
            client._cache_key("merkezler", {"il": "İstanbul"}),
            client._cache_key("merkezler", {"il": "istanbul"}),
            client._cache_key("merkezler", {"il": "İSTANBUL"}),
            client._cache_key("merkezler", {"il": "istanbul%20"}),
        ]

        self.assertEqual(len(set(anahtarlar)), 1)
        self.assertLessEqual(len(anahtarlar[0]), 180)
        self.assertNotIn("İstanbul", anahtarlar[0])
        self.assertTrue(anahtarlar[0].startswith("mgm-api:v2:mgm:"))

    def test_cache_key_source_bilgisiyle_ayrilir(self):
        client = MGMWeather()

        mgm_key = client._cache_key("sondurumlar", {"merkezid": 1})
        open_meteo_key = client._cache_key("open-meteo-guncel", {"merkezid": 1})

        self.assertNotEqual(mgm_key, open_meteo_key)
        self.assertIn(":mgm:", mgm_key)
        self.assertIn(":open-meteo:", open_meteo_key)

    def test_cache_yazmadan_once_json_response_schema_dogrulanir(self):
        client = MGMWeather(cache_ttl_seconds=60)

        with self.assertRaises(MGMWeatherError):
            client._cache_set("schema-key", {"deger": float("nan")})
        with self.assertRaises(MGMWeatherError):
            client._cache_set("schema-key", "kullanici verisi")

    def test_gun_dogumu_batimi_ayni_konum_icin_cache_lenir(self):
        payload = {
            "results": {
                "sunrise": "2026-08-14T04:00:00+00:00",
                "sunset": "2026-08-14T18:30:00+00:00",
            }
        }
        client = MGMWeather(cache_ttl_seconds=3600)
        fake_session = _CountingSession(payload)
        client.session = fake_session

        ilk = client.gun_dogumu_batimi(40.98, 29.02)
        ikinci = client.gun_dogumu_batimi(40.98, 29.02)

        self.assertEqual(fake_session.calls, 1)
        self.assertEqual(ilk, ikinci)
        self.assertEqual(ilk["gunDogumu"], "07:00")
        self.assertEqual(ilk["gunBatimi"], "21:30")

    def test_gun_dogumu_batimi_farkli_konumda_istek_tekrarlanir(self):
        payload = {
            "results": {
                "sunrise": "2026-08-14T04:00:00+00:00",
                "sunset": "2026-08-14T18:30:00+00:00",
            }
        }
        client = MGMWeather(cache_ttl_seconds=3600)
        fake_session = _CountingSession(payload)
        client.session = fake_session

        client.gun_dogumu_batimi(40.98, 29.02)
        client.gun_dogumu_batimi(41.02, 28.97)

        self.assertEqual(fake_session.calls, 2)


class _SinirliYanitliSession:
    """İlk N istekte farklı, sonrasında aynı yükü döndüren sahte oturum.

    SWR akışını test etmek için `_cached_get`'ten gelen istek sayısını ve
    dönen veriyi gözlemlemeye yarar.
    """

    def __init__(self, yukler):
        self.yukler = list(yukler)
        self.calls = 0

    def get(self, url, **kwargs):
        yuk = self.yukler[min(self.calls, len(self.yukler) - 1)]
        self.calls += 1
        return _DummyResponse(yuk)


class TestStaleWhileRevalidate(unittest.TestCase):
    def _istek(self, client, path, params):
        return client._get(path, params)

    def test_stale_iken_eski_veri_doner_ve_arka_planda_yenilenir(self):
        eski_yuk = [{"deger": 1}]
        yeni_yuk = [{"deger": 2}]
        session = _SinirliYanitliSession([eski_yuk, yeni_yuk])
        client = MGMWeather(
            cache_ttl_seconds=1,
            stale_while_revalidate_seconds=300,
            timeout=1,
        )
        client.session = session
        # 1. istek: cache miss -> eski yük
        ilk = self._istek(client, "merkezler", {"il": "ankara"})
        self.assertEqual(ilk, eski_yuk)

        # TTL geçsin (1 sn) stale pencere içinde kalsın
        time.sleep(1.2)

        # 2. istek: stale -> eski veri anında döner arka planda yenileme başlar
        ikinci = self._istek(client, "merkezler", {"il": "ankara"})
        self.assertEqual(ikinci, eski_yuk)
        self.assertGreaterEqual(session.calls, 1)

        # Arka plan thread'i ayrı bir thread'de asenkron çalışıyor; sabit
        # bir sleep'e güvenmek yerine, cache'in gerçekten güncellenmesini
        # (en fazla ~2 sn) deterministik biçimde bekliyoruz.
        ucuncu = None
        for _ in range(100):
            ucuncu = self._istek(client, "merkezler", {"il": "ankara"})
            if ucuncu == yeni_yuk:
                break
            time.sleep(0.02)
        self.assertEqual(ucuncu, yeni_yuk)

    def test_swr_kapaliyken_stale_veri_donmez(self):
        yuk = [{"deger": 1}]
        session = _SinirliYanitliSession([yuk, yuk])
        client = MGMWeather(
            cache_ttl_seconds=1,
            stale_while_revalidate_seconds=0,
            timeout=1,
        )
        client.session = session

        ilk = self._istek(client, "merkezler", {"il": "ankara"})
        time.sleep(1.2)
        ikinci = self._istek(client, "merkezler", {"il": "ankara"})

        # SWR kapalı: TTL dolunca bloklayıcı yeniden yükleme yapılır (2. çağrı)
        self.assertEqual(ilk, yuk)
        self.assertEqual(ikinci, yuk)
        self.assertEqual(session.calls, 2)

    def test_stale_pencere_asilinca_bloklayici_yenileme_olur(self):
        eski_yuk = [{"deger": 1}]
        yeni_yuk = [{"deger": 2}]
        session = _SinirliYanitliSession([eski_yuk, yeni_yuk])
        client = MGMWeather(
            cache_ttl_seconds=1,
            stale_while_revalidate_seconds=1,
            timeout=1,
        )
        client.session = session

        self._istek(client, "merkezler", {"il": "ankara"})
        time.sleep(2.2)  # TTL (1) + SWR (1) toplam ömür doldu

        sonuc = self._istek(client, "merkezler", {"il": "ankara"})
        self.assertEqual(sonuc, yeni_yuk)
        self.assertEqual(session.calls, 2)

    def test_yenileme_kilidi_tektir(self):
        client = MGMWeather(cache_ttl_seconds=60)
        key = "test-key"

        ilk = client._renew_try_lock(key)
        ikinci = client._renew_try_lock(key)
        self.assertTrue(ilk)
        self.assertFalse(ikinci)

        client._renew_release(key)
        ucuncu = client._renew_try_lock(key)
        self.assertTrue(ucuncu)
        client._renew_release(key)

    def test_single_flight_es_zamanli_yuklemede_tek_istek(self):
        client = MGMWeather(cache_ttl_seconds=60)
        yukleme_sayisi = 0
        kilit = threading.Lock()

        def yavas_loader():
            nonlocal yukleme_sayisi
            with kilit:
                yukleme_sayisi += 1
            time.sleep(0.2)
            return [{"deger": yukleme_sayisi}]

        sonuclar = []
        hatalar = []

        def istek_atan():
            try:
                sonuclar.append(client._yukle_singleton("single-key", yavas_loader))
            except Exception as exc:
                hatalar.append(exc)

        ipler = [threading.Thread(target=istek_atan) for _ in range(5)]
        for ip in ipler:
            ip.start()
        for ip in ipler:
            ip.join()

        self.assertEqual(hatalar, [])
        self.assertEqual(yukleme_sayisi, 1)
        self.assertEqual(len(sonuclar), 5)
        self.assertTrue(all(s == sonuclar[0] for s in sonuclar))

    def test_redis_saglik_ozeti_redis_kapaliyken_skip(self):
        client = MGMWeather()
        self.assertEqual(client.redis_saglik_ozeti(), {"durum": "skip"})


class _PatlayanSession:
    """Her çağrıda bağlantı hatası fırlatan sahte oturum (MGM kesintisi)."""

    def __init__(self):
        self.calls = 0

    def get(self, url, **kwargs):
        self.calls += 1
        raise requests.ConnectionError("bağlantı reddedildi")


class _AyarlanabilirSession:
    """İlk `basarisiz_sayisi` çağrıda hata fırlatan, sonrasında başarılı
    yanıt dönen sahte oturum. Yarı açık deneme senaryolarını test etmek
    için kullanılır."""

    def __init__(self, basarisiz_sayisi, payload):
        self.basarisiz_sayisi = basarisiz_sayisi
        self.payload = payload
        self.calls = 0

    def get(self, url, **kwargs):
        self.calls += 1
        if self.calls <= self.basarisiz_sayisi:
            raise requests.ConnectionError("bağlantı reddedildi")
        return _DummyResponse(self.payload)


class _BasariliSonraPatlayanSession:
    """İlk çağrıda başarılı yanıt döner, sonraki HER çağrıda bağlantı
    hatası fırlatır (kalıcı MGM kesintisi simülasyonu). Son Bilinen İyi
    Değer (LKG) fallback testleri için kullanılır."""

    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def get(self, url, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return _DummyResponse(self.payload)
        raise requests.ConnectionError("bağlantı reddedildi (kalıcı kesinti simülasyonu)")


class _SahtePipeline:
    """Gerçek redis-py pipeline'ının çok küçük bir alt kümesini taklit
    eder: setex() çağrılarını kuyruğa alır, execute() hepsini tek
    seferde asıl sahte istemcinin store'una yazar."""

    def __init__(self, store: dict[str, str]):
        self._store = store
        self._kuyruk: list[tuple[str, str]] = []

    def setex(self, key, _ttl, value):
        self._kuyruk.append((key, value))
        return self

    def execute(self):
        for key, value in self._kuyruk:
            self._store[key] = value
        sonuc = [True] * len(self._kuyruk)
        self._kuyruk = []
        return sonuc


class _SahteRedisClient:
    """`redis.Redis`'in bu testler için gereken çok küçük bir alt
    kümesini taklit eden, gerçek bir Redis sunucusu gerektirmeyen
    bellek içi sahte istemci. `pipeline()` çağrı sayısını sayar, böylece
    `_redis_cift_yaz`'ın gerçekten TEK round-trip kullandığı (ayrı ayrı
    iki setex değil) doğrulanabilir."""

    def __init__(self):
        self.store: dict[str, str] = {}
        self.pipeline_call_count = 0
        self.setex_call_count = 0

    def get(self, key):
        return self.store.get(key)

    def setex(self, key, _ttl, value):
        self.setex_call_count += 1
        self.store[key] = value
        return True

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return False
        self.store[key] = value
        return True

    def delete(self, key):
        self.store.pop(key, None)
        return 1

    def ping(self):
        return True

    def pipeline(self, transaction=True):
        self.pipeline_call_count += 1
        return _SahtePipeline(self.store)


class TestRedisPipelineYazimi(unittest.TestCase):
    """_redis_cift_yaz: normal cache + LKG yazımını, ikisi de aktifse
    ayrı ayrı iki setex yerine TEK bir Redis pipeline round-trip'inde
    birleştirir."""

    def test_ikisi_de_aktifken_tek_pipeline_cagrisi_yapilir_iki_ayri_setex_degil(self):
        redis_client = _SahteRedisClient()
        client = MGMWeather(
            cache_ttl_seconds=60,
            lkg_aktif=True,
            lkg_ttl_saniye=100,
            redis_client=redis_client,
        )

        client._redis_cift_yaz("test-anahtar", {"deger": 1})

        self.assertEqual(redis_client.pipeline_call_count, 1)
        self.assertEqual(redis_client.setex_call_count, 0)  # pipeline üzerinden gitti
        self.assertIn(client._redis_key("test-anahtar"), redis_client.store)
        self.assertIn(client._redis_lkg_key("test-anahtar"), redis_client.store)

    def test_pipeline_ile_yazilan_veri_normal_okuma_ile_geri_gelir(self):
        redis_client = _SahteRedisClient()
        client = MGMWeather(
            cache_ttl_seconds=60, lkg_aktif=True, lkg_ttl_saniye=100, redis_client=redis_client
        )

        client._redis_cift_yaz("test-anahtar", {"deger": 42})

        ana_sonuc = client._redis_get("test-anahtar")
        lkg_sonuc = client._redis_lkg_get("test-anahtar")
        self.assertEqual(ana_sonuc[0], {"deger": 42})
        self.assertEqual(lkg_sonuc, {"deger": 42})

    def test_lkg_kapaliyken_pipeline_kullanilmaz_tek_setex_yeterli(self):
        redis_client = _SahteRedisClient()
        client = MGMWeather(
            cache_ttl_seconds=60, lkg_aktif=False, redis_client=redis_client
        )

        client._redis_cift_yaz("test-anahtar", {"deger": 1})

        self.assertEqual(redis_client.pipeline_call_count, 0)
        self.assertEqual(redis_client.setex_call_count, 1)
        self.assertIn(client._redis_key("test-anahtar"), redis_client.store)
        self.assertNotIn(client._redis_lkg_key("test-anahtar"), redis_client.store)

    def test_ana_cache_kapaliyken_sadece_lkg_yazilir_pipeline_kullanilmaz(self):
        redis_client = _SahteRedisClient()
        client = MGMWeather(
            cache_ttl_seconds=0, lkg_aktif=True, lkg_ttl_saniye=100, redis_client=redis_client
        )

        client._redis_cift_yaz("test-anahtar", {"deger": 1})

        self.assertEqual(redis_client.pipeline_call_count, 0)
        self.assertNotIn(client._redis_key("test-anahtar"), redis_client.store)
        self.assertIn(client._redis_lkg_key("test-anahtar"), redis_client.store)

    def test_gercek_basarili_istekte_pipeline_gercekten_kullanilir(self):
        # Uçtan uca: gerçek bir _get() çağrısı, arkada _yukle_singleton
        # üzerinden _redis_cift_yaz'a ulaşıp pipeline'ı tetikliyor mu?
        redis_client = _SahteRedisClient()
        payload = [{"il": "Ankara"}]
        session = _CountingSession(payload)
        client = MGMWeather(
            cache_ttl_seconds=60,
            lkg_aktif=True,
            lkg_ttl_saniye=100,
            redis_client=redis_client,
            timeout=1,
            retry_total=0,
        )
        client.session = session

        sonuc = client._get("merkezler", {"il": "ankara"})

        self.assertEqual(sonuc, payload)
        self.assertEqual(redis_client.pipeline_call_count, 1)
        self.assertEqual(redis_client.setex_call_count, 0)


class TestSonBilinenIyiDeger(unittest.TestCase):
    """LKG: TTL + SWR penceresi de dolup gerçek istek başarısız olunca,
    normal cache'ten tamamen ayrı, çok daha uzun ömürlü bir son çare
    katmanından yanıt dönülür — sistem tamamen "çevrimdışı" görünmez."""

    def _istek(self, client, path, params):
        return client._get(path, params)

    @staticmethod
    def _sayac(etiket: str) -> float:
        return CACHE_SONUC_SAYAC.labels(sonuc=etiket)._value.get()

    def test_ttl_ve_swr_dolup_gercek_istek_basarisiz_olunca_lkg_donulur(self):
        iyi_yuk = [{"deger": 1}]
        session = _BasariliSonraPatlayanSession(iyi_yuk)
        client = MGMWeather(
            cache_ttl_seconds=1,
            stale_while_revalidate_seconds=1,
            lkg_ttl_saniye=10,
            timeout=1,
            retry_total=0,
        )
        client.session = session

        ilk = self._istek(client, "merkezler", {"il": "ankara"})
        self.assertEqual(ilk, iyi_yuk)

        # TTL (1sn) + SWR (1sn) ikisi de dolsun
        time.sleep(2.3)

        lkg_once = self._sayac("lkg_fallback")
        ikinci = self._istek(client, "merkezler", {"il": "ankara"})

        self.assertEqual(ikinci, iyi_yuk)  # hata fırlamadı, LKG'den geldi
        self.assertGreaterEqual(session.calls, 2)  # gerçek istek gerçekten denendi
        self.assertEqual(self._sayac("lkg_fallback"), lkg_once + 1)

    def test_lkg_kapaliyken_eski_davranis_korunur_hata_firlatilir(self):
        iyi_yuk = [{"deger": 1}]
        session = _BasariliSonraPatlayanSession(iyi_yuk)
        client = MGMWeather(
            cache_ttl_seconds=1,
            stale_while_revalidate_seconds=1,
            lkg_aktif=False,
            timeout=1,
            retry_total=0,
        )
        client.session = session

        self._istek(client, "merkezler", {"il": "ankara"})
        time.sleep(2.3)

        with self.assertRaises(MGMWeatherError):
            self._istek(client, "merkezler", {"il": "ankara"})

    def test_lkg_suresi_de_dolmussa_hata_firlatilir(self):
        iyi_yuk = [{"deger": 1}]
        session = _BasariliSonraPatlayanSession(iyi_yuk)
        client = MGMWeather(
            cache_ttl_seconds=1,
            stale_while_revalidate_seconds=1,
            lkg_ttl_saniye=1,
            timeout=1,
            retry_total=0,
        )
        client.session = session

        self._istek(client, "merkezler", {"il": "ankara"})
        # TTL + SWR + LKG ömrünün hepsi dolsun
        time.sleep(3.3)

        with self.assertRaises(MGMWeatherError):
            self._istek(client, "merkezler", {"il": "ankara"})

    def test_basarili_yanit_normal_cache_akisini_bozmaz(self):
        # LKG eklenmeden önceki normal taze-hit davranışı hâlâ çalışmalı.
        iyi_yuk = [{"deger": 1}]
        session = _CountingSession(iyi_yuk)
        client = MGMWeather(cache_ttl_seconds=60, timeout=1, retry_total=0)
        client.session = session

        ilk = self._istek(client, "merkezler", {"il": "ankara"})
        ikinci = self._istek(client, "merkezler", {"il": "ankara"})
        self.assertEqual(ilk, iyi_yuk)
        self.assertEqual(ikinci, iyi_yuk)
        self.assertEqual(session.calls, 1)  # ikinci istek cache'ten (LKG'den değil)


class TestCircuitBreaker(unittest.TestCase):
    def test_esik_asilinca_devre_acilir_ve_istek_atlanir(self):
        session = _PatlayanSession()
        client = MGMWeather(
            cache_ttl_seconds=0,
            timeout=1,
            retry_total=0,
            circuit_breaker_failure_threshold=3,
            circuit_breaker_window_seconds=30,
            circuit_breaker_open_seconds=60,
        )
        client.session = session

        for _ in range(3):
            with self.assertRaises(MGMWeatherError):
                client._get("merkezler", {"il": "ankara"})

        self.assertEqual(session.calls, 3)
        self.assertEqual(client.circuit_breaker_saglik_ozeti(), {"durum": "acik"})

        # Devre açıkken 4. çağrı ağa hiç gitmemeli, doğrudan hata dönmeli.
        with self.assertRaises(MGMCircuitOpenError):
            client._get("merkezler", {"il": "ankara"})
        self.assertEqual(session.calls, 3)

    def test_pencere_disindaki_hatalar_devreyi_actirmaz(self):
        session = _PatlayanSession()
        client = MGMWeather(
            cache_ttl_seconds=0,
            timeout=1,
            retry_total=0,
            circuit_breaker_failure_threshold=3,
            circuit_breaker_window_seconds=0.3,
            circuit_breaker_open_seconds=60,
        )
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client._get("merkezler", {"il": "ankara"})
        time.sleep(0.4)  # pencere dışına çık
        with self.assertRaises(MGMWeatherError):
            client._get("merkezler", {"il": "ankara"})
        with self.assertRaises(MGMWeatherError):
            client._get("merkezler", {"il": "ankara"})

        # Pencere kaydığı için sadece son 2 hata sayılır, devre açılmaz.
        self.assertEqual(client.circuit_breaker_saglik_ozeti(), {"durum": "kapali"})
        self.assertEqual(session.calls, 3)

    def test_acik_devre_suresi_dolunca_yari_acik_deneme_basarili_olursa_kapanir(self):
        session = _AyarlanabilirSession(basarisiz_sayisi=2, payload=[{"istasyonId": 1}])
        client = MGMWeather(
            cache_ttl_seconds=0,
            timeout=1,
            retry_total=0,
            circuit_breaker_failure_threshold=2,
            circuit_breaker_window_seconds=30,
            circuit_breaker_open_seconds=0.3,
        )
        client.session = session

        for _ in range(2):
            with self.assertRaises(MGMWeatherError):
                client._get("merkezler", {"il": "ankara"})
        self.assertEqual(client.circuit_breaker_saglik_ozeti(), {"durum": "acik"})

        # open_seconds dolmadan istek atlanmaya devam eder.
        with self.assertRaises(MGMCircuitOpenError):
            client._get("merkezler", {"il": "ankara"})
        self.assertEqual(session.calls, 2)

        time.sleep(0.4)  # open_seconds doldu -> yarı açık
        sonuc = client._get("merkezler", {"il": "ankara"})
        self.assertEqual(sonuc, session.payload)
        self.assertEqual(session.calls, 3)
        self.assertEqual(client.circuit_breaker_saglik_ozeti(), {"durum": "kapali"})

    def test_yari_acik_deneme_basarisiz_olursa_devre_tekrar_acilir(self):
        session = _PatlayanSession()
        client = MGMWeather(
            cache_ttl_seconds=0,
            timeout=1,
            retry_total=0,
            circuit_breaker_failure_threshold=1,
            circuit_breaker_window_seconds=30,
            circuit_breaker_open_seconds=0.3,
        )
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client._get("merkezler", {"il": "ankara"})
        self.assertEqual(client.circuit_breaker_saglik_ozeti(), {"durum": "acik"})

        time.sleep(0.4)  # yarı açık deneme hakkı doğar
        with self.assertRaises(MGMWeatherError):
            client._get("merkezler", {"il": "ankara"})
        self.assertEqual(client.circuit_breaker_saglik_ozeti(), {"durum": "acik"})
        self.assertEqual(session.calls, 2)

    def test_devre_acikken_stale_cache_verisi_donmeye_devam_eder(self):
        """Redis/in-memory cache tampon görevi görür: breaker açık olsa da
        stale-while-revalidate penceresindeki eski veri kullanıcıya
        dönmeye devam eder, sadece arka plandaki asıl ağ isteği atlanır."""
        eski_yuk = [{"deger": 1}]
        session = _PatlayanSession()
        client = MGMWeather(
            cache_ttl_seconds=1,
            stale_while_revalidate_seconds=300,
            timeout=1,
            retry_total=0,
            circuit_breaker_failure_threshold=1,
            circuit_breaker_window_seconds=30,
            circuit_breaker_open_seconds=60,
        )
        # Önce cache'i başarılı bir yanıtla doldur.
        basarili_session = _CountingSession(eski_yuk)
        client.session = basarili_session
        ilk = client._get("merkezler", {"il": "ankara"})
        self.assertEqual(ilk, eski_yuk)

        # Devreyi patlayan oturumla aç.
        client.session = session
        time.sleep(1.2)  # TTL geçsin, stale pencereye düşsün
        ikinci = client._get("merkezler", {"il": "ankara"})
        self.assertEqual(ikinci, eski_yuk)

        # Devrenin açılması, arka planda asenkron çalışan yenileme
        # denemesinin başarısız olmasına bağlı; sabit bir sleep'e
        # güvenmek yerine deterministik olarak (en fazla ~2 sn) bekliyoruz.
        durum = None
        for _ in range(100):
            durum = client.circuit_breaker_saglik_ozeti()
            if durum == {"durum": "acik"}:
                break
            time.sleep(0.02)
        self.assertEqual(durum, {"durum": "acik"})

        ucuncu = client._get("merkezler", {"il": "ankara"})
        self.assertEqual(ucuncu, eski_yuk)  # devre açık: hâlâ eski veri


class _UrlBazliSession:
    """URL'nin içerdiği alt path'e göre farklı davranan sahte session.
    MGM/Open-Meteo fallback senaryolarını (aynı istek zincirinde bazı
    uçların başarılı, bazılarının başarısız olması) test etmek için."""

    def __init__(self, davranislar):
        # davranislar: {url_parcasi: yük_sözlüğü_veya_Exception}
        self.davranislar = davranislar
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        for parca, davranis in self.davranislar.items():
            if parca in url:
                if isinstance(davranis, Exception):
                    raise davranis
                return _DummyResponse(davranis)
        raise AssertionError(f"Beklenmeyen URL çağrıldı: {url}")


def _open_meteo_basarili_yuk(sicaklik=21.4):
    return {
        "current": {
            "temperature_2m": sicaklik,
            "relative_humidity_2m": 60,
            "wind_speed_10m": 10.5,
            "wind_direction_10m": 180,
            "surface_pressure": 1012.0,
            "pressure_msl": 1015.0,
            "weather_code": 1,
            "time": "2026-08-15T09:00",
        }
    }


class TestOpenMeteoFallback(unittest.TestCase):
    def test_mgm_basariliysa_fallback_hic_denenmez(self):
        session = _UrlBazliSession(
            {
                "sondurumlar": [{"sicaklik": 25.0, "hadiseKodu": "A", "veriZamani": "x"}],
                "open-meteo.com": _open_meteo_basarili_yuk(),
            }
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        veri = client.guncel_durum_yedekli(17062, 40.98, 28.87)
        self.assertEqual(veri["kaynak"], "mgm")
        self.assertEqual(veri["sicaklik"], 25.0)
        self.assertTrue(all("open-meteo" not in u for u in session.calls))

    def test_mgm_hata_verince_open_meteo_ya_dusuluyor(self):
        session = _UrlBazliSession(
            {
                "sondurumlar": requests.ConnectionError("bağlantı reddedildi"),
                "open-meteo.com": _open_meteo_basarili_yuk(sicaklik=18.2),
            }
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        veri = client.guncel_durum_yedekli(17062, 40.98, 28.87)
        self.assertEqual(veri["kaynak"], "open-meteo")
        self.assertEqual(veri["sicaklik"], 18.2)
        self.assertEqual(veri["durum"], "Genel Olarak Açık")  # WMO kod 1
        self.assertEqual(veri["istasyonId"], 17062)

    def test_mgm_hata_ve_konum_yoksa_fallback_denenmez_orijinal_hata_doner(self):
        session = _UrlBazliSession({"sondurumlar": requests.ConnectionError("x")})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError) as ctx:
            client.guncel_durum_yedekli(17062)  # enlem/boylam verilmedi
        self.assertIn("bağlanılamadı", str(ctx.exception))
        self.assertTrue(all("open-meteo" not in u for u in session.calls))

    def test_ikisi_de_basarisizsa_birlesik_hata_mesaji_verilir(self):
        session = _UrlBazliSession(
            {
                "sondurumlar": requests.ConnectionError("mgm çöktü"),
                "open-meteo.com": requests.ConnectionError("open-meteo de çöktü"),
            }
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError) as ctx:
            client.guncel_durum_yedekli(17062, 40.98, 28.87)
        mesaj = str(ctx.exception)
        self.assertIn("MGM", mesaj)
        self.assertIn("Open-Meteo", mesaj)

    def test_hava_durumu_mgm_cokse_bile_fallback_ile_doner(self):
        merkez_yuk = [
            {
                "il": "İstanbul",
                "ilce": "Bakırköy",
                "istasyonId": 17062,
                "enlem": 40.98,
                "boylam": 28.87,
            }
        ]
        session = _UrlBazliSession(
            {
                "merkezler": merkez_yuk,
                "sondurumlar": requests.ConnectionError("mgm çöktü"),
                "tahminler/gunluk": requests.ConnectionError("mgm çöktü"),
                "open-meteo.com": _open_meteo_basarili_yuk(sicaklik=19.9),
                "sunrise-sunset.org": {
                    "results": {
                        "sunrise": "2026-08-15T03:00:00+00:00",
                        "sunset": "2026-08-15T16:00:00+00:00",
                    }
                },
            }
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.hava_durumu("İstanbul", "Bakırköy")
        self.assertEqual(sonuc["guncel"]["kaynak"], "open-meteo")
        self.assertEqual(sonuc["guncel"]["sicaklik"], 19.9)
        self.assertEqual(sonuc["tahmin"], [])  # tahmin fallback'i yok, boş liste


class TestRedisBaslangicYenidenDeneme(unittest.TestCase):
    """Render/Docker Compose gibi ortamlarda web servis ile Redis'in
    yaklaşık eşzamanlı başlatılması, ilk ping'in geçici olarak (DNS henüz
    hazır değilken) başarısız olmasına yol açabiliyor. Bu, gerçek bir
    yanlış yapılandırmadan ayırt edilmeli. Birkaç deneme sonra toparlanmalı,
    ama denemeler gerçekten tükenirse hâlâ sert şekilde hata vermeli."""

    def test_gecici_baglanti_hatasi_birkac_denemeden_sonra_toparlanir(self):
        import redis as redis_module

        sahte_client = MagicMock()
        sahte_client.ping.side_effect = [
            redis_module.exceptions.ConnectionError("dns henüz hazır değil"),
            redis_module.exceptions.ConnectionError("dns henüz hazır değil"),
            True,
        ]

        with (
            patch("redis.Redis.from_url", return_value=sahte_client),
            patch("mgm_client.REDIS_STARTUP_RETRY_DELAY_SECONDS", 0.01),
        ):
            client = MGMWeather(redis_url="redis://sahte-host:6379/0")

        self.assertTrue(client._redis_available)
        self.assertEqual(sahte_client.ping.call_count, 3)

    def test_denemeler_tukenirse_hata_firlatilir(self):
        import redis as redis_module

        sahte_client = MagicMock()
        sahte_client.ping.side_effect = redis_module.exceptions.ConnectionError(
            "gerçekten çökük"
        )

        with (
            patch("redis.Redis.from_url", return_value=sahte_client),
            patch("mgm_client.REDIS_STARTUP_RETRY_DELAY_SECONDS", 0.01),
            patch("mgm_client.REDIS_STARTUP_RETRY_ATTEMPTS", 3),self.assertRaises(MGMWeatherError) as ctx
        ):
            MGMWeather(redis_url="redis://sahte-host:6379/0")

        self.assertEqual(sahte_client.ping.call_count, 3)
        self.assertIn("3 denemeden", str(ctx.exception))


class _IlceFarkindaSession:
    """merkezler isteklerinde `il`/`ilce` parametrelerine göre farklı sahte
    yanıt döner. MGM'nin gerçek (canlıda doğrulanmış) davranışını taklit
    eder: il-only sorgu o ilin sadece varsayılan istasyonunu döner, il+ilce
    sorgusu o ilçeye özel (farklı) bir istasyon döner."""

    def __init__(self):
        self.calls: list[dict] = []

    def get(self, url, params=None, **kwargs):
        params = dict(params or {})
        self.calls.append(params)
        if "merkezler" not in url:
            raise AssertionError(f"Beklenmeyen URL: {url}")
        il, ilce = params.get("il"), params.get("ilce")
        if il == "istanbul" and not ilce:
            return _DummyResponse(
                [{"il": "İstanbul", "ilce": "Bakırköy", "istasyonId": 93401,
                  "enlem": 40.98, "boylam": 28.82}]
            )
        if il == "istanbul" and ilce == "kadikoy":
            return _DummyResponse(
                [{"il": "İstanbul", "ilce": "Kadıköy", "istasyonId": 93409,
                  "enlem": 40.99, "boylam": 29.02}]
            )
        if il == "istanbul" and ilce == "olmayanilce":
            return _DummyResponse([])  # MGM: bulunamadı, boş dizi
        raise AssertionError(f"Beklenmeyen params: {params}")


class TestIlceDogrudanSorgu(unittest.TestCase):
    """MGM'nin merkezler uç noktası il-only sorguda o ilin sadece bir
    (varsayılan) istasyonunu döner, tüm ilçelerini değil. Bu canlıda
    doğrulandı (İstanbul: il=istanbul -> yalnızca Bakırköy, ama
    il=istanbul&ilce=kadikoy -> ayrı ve doğru bir sonuç döner). Doğru
    davranış: ilce verildiğinde MGM'ye doğrudan parametre olarak
    gönderilmeli, il_istasyonlari()'nin dar listesinde client-side arama
    yapılmamalı."""

    def test_ilce_verilmezse_ilin_varsayilan_istasyonu_doner(self):
        session = _IlceFarkindaSession()
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        istasyon = client.ilce_istasyonu("istanbul")
        self.assertEqual(istasyon["ilce"], "Bakırköy")

    def test_ilce_mgmye_dogrudan_parametre_olarak_gonderilir(self):
        session = _IlceFarkindaSession()
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        istasyon = client.ilce_istasyonu("istanbul", "kadikoy")
        self.assertEqual(istasyon["ilce"], "Kadıköy")
        self.assertEqual(istasyon["istasyonId"], 93409)
        self.assertTrue(any(c.get("ilce") == "kadikoy" for c in session.calls))

    def test_mgmde_gercekten_olmayan_ilce_icin_durust_hata_verir(self):
        session = _IlceFarkindaSession()
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError) as ctx:
            client.ilce_istasyonu("istanbul", "olmayanilce")
        mesaj = str(ctx.exception)
        # Artık "Kullanılabilir ilçe(ler): X" gibi yanlışlıkla tam liste
        # iddia eden bir ifade yok, sadece varsayılan istasyonu öneriyor.
        self.assertNotIn("Kullanılabilir ilçe(ler)", mesaj)
        self.assertIn("Bakırköy", mesaj)


class _AkilliAramaSession:
    """/ara için gereken tüm dış servisleri tek bir sahte
    oturumda birleştirir. Her testin ihtiyacına göre `merkezler_davranisi`
    ve `geocode_sonucu`/`geocode_sorgu_bazli` enjekte edilir."""

    def __init__(self, merkezler_davranisi=None, geocode_sonucu=None, geocode_sorgu_bazli=None):
        # merkezler_davranisi: {(il, ilce_veya_None): [kayit, ...]}
        # geocode_sorgu_bazli verilirse (sorgu_metni -> sonuç_listesi)
        # geocode_sonucu'ndan önceliklidir, sorgu metnine göre farklı
        # yanıt dönmek gerektiğinde kullanılır.
        self.merkezler_davranisi = merkezler_davranisi or {}
        self.geocode_sonucu = geocode_sonucu if geocode_sonucu is not None else []
        self.geocode_sorgu_bazli = geocode_sorgu_bazli or {}
        self.calls: list[tuple] = []

    def get(self, url, params=None, **kwargs):
        params = dict(params or {})
        self.calls.append((url, params))
        if "geocoding-api.open-meteo.com" in url:
            sorgu_metni = params.get("name")
            if sorgu_metni in self.geocode_sorgu_bazli:
                return _DummyResponse({"results": self.geocode_sorgu_bazli[sorgu_metni]})
            return _DummyResponse({"results": self.geocode_sonucu})
        if "merkezler" in url:
            anahtar = (params.get("il"), params.get("ilce"))
            return _DummyResponse(self.merkezler_davranisi.get(anahtar, []))
        if "sondurumlar" in url:
            return _DummyResponse([{"sicaklik": 20.0, "hadiseKodu": "A", "veriZamani": "x"}])
        if "tahminler/gunluk" in url:
            return _DummyResponse([])
        if "sunrise-sunset" in url:
            return _DummyResponse(
                {"results": {"sunrise": "2026-08-15T03:00:00+00:00", "sunset": "2026-08-15T16:00:00+00:00"}}
            )
        if "api.open-meteo.com" in url:  # güncel durum
            return _DummyResponse(_open_meteo_basarili_yuk())
        raise AssertionError(f"Beklenmeyen URL: {url} params={params}")


class TestAkilliAramaCozumleyici(unittest.TestCase):
    """akilli_yer_bul()'un üç katmanını (tam eşleşme, parçalama, geocoding)
    ve belirsizlik/bulunamama durumlarını test eder."""

    def test_katman1_tam_eslesme_ag_istegi_atmadan_cozulur(self):
        session = _AkilliAramaSession()
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.akilli_yer_bul("istanbul")
        self.assertEqual(sonuc, {"durum": "cozuldu", "yontem": "il-eslesme", "il": "İstanbul", "ilce": None})
        self.assertEqual(session.calls, [])  # tier 1: hiç ağ isteği yok

    def test_katman1_typo_toleransli_calisir(self):
        session = _AkilliAramaSession()
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.akilli_yer_bul("istambul")  # typo
        self.assertEqual(sonuc["il"], "İstanbul")

    def test_katman2_parcalama_ile_ilce_dogrudan_mgmye_gonderilir(self):
        session = _AkilliAramaSession(
            merkezler_davranisi={
                ("istanbul", "kadikoy"): [
                    {"il": "İstanbul", "ilce": "Kadıköy", "istasyonId": 93409,
                     "enlem": 40.99, "boylam": 29.02}
                ],
            }
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.akilli_yer_bul("kadikoy/istanbul")
        self.assertEqual(sonuc["durum"], "cozuldu")
        self.assertEqual(sonuc["yontem"], "il-ilce-parcalama")
        self.assertEqual(sonuc["il"], "İstanbul")
        self.assertEqual(sonuc["ilce"], "Kadıköy")
        # il ve ilce doğru sırada olsa da olmasa da (kadikoy/istanbul VE
        # istanbul/kadikoy) çözülebilmeli
        sonuc2 = client.akilli_yer_bul("istanbul kadikoy")
        self.assertEqual(sonuc2["ilce"], "Kadıköy")

    def test_katman3_geocoding_mgmde_bulunan_ilceyle_cozulur(self):
        session = _AkilliAramaSession(
            merkezler_davranisi={
                ("istanbul", "besiktas"): [
                    {"il": "İstanbul", "ilce": "Beşiktaş", "istasyonId": 93410,
                     "enlem": 41.04, "boylam": 29.01}
                ],
            },
            geocode_sonucu=[
                {"name": "Beşiktaş", "admin1": "İstanbul", "country": "Türkiye",
                 "country_code": "TR", "latitude": 41.04, "longitude": 29.01},
            ],
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.akilli_yer_bul("besiktass")  # tier1/2 çözemez, geocoding devreye girer
        self.assertEqual(sonuc["durum"], "cozuldu")
        self.assertEqual(sonuc["yontem"], "geocoding-mgm")
        self.assertEqual(sonuc["il"], "İstanbul")
        self.assertEqual(sonuc["ilce"], "Beşiktaş")

    def test_katman3_mgmde_olmayan_mahalle_dogrudan_open_meteoya_duser(self):
        session = _AkilliAramaSession(
            merkezler_davranisi={},  # MGM Maslak'ı hiç tanımıyor
            geocode_sonucu=[
                {"name": "Maslak", "admin1": "İstanbul", "country": "Türkiye",
                 "country_code": "TR", "latitude": 41.11, "longitude": 29.02},
            ],
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.akilli_yer_bul("maslak itü")
        self.assertEqual(sonuc["durum"], "cozuldu")
        self.assertEqual(sonuc["yontem"], "geocoding-dogrudan")
        self.assertEqual(sonuc["il"], "İstanbul")
        self.assertEqual(sonuc["ilce"], "Maslak")
        self.assertEqual(sonuc["enlem"], 41.11)

    def test_katman3_birlesik_sorgu_bos_donerse_tek_kelime_denenir(self):
        """Regresyon: canlıda 'maslak itü' Open-Meteo'da birleşik metin
        olarak hiç sonuç vermiyordu (GeoNames'te böyle bir kayıt yok,
        İTÜ bir kurum, yer adı değil). Tam sorgu boş dönerse kelimeler
        tek tek denenmeli, 'maslak' tek başına bulunmalı."""
        session = _AkilliAramaSession(
            merkezler_davranisi={},
            geocode_sorgu_bazli={
                "maslak itü": [],  # gerçek Open-Meteo davranışı: birleşik sonuç yok
                "maslak": [
                    {"name": "Maslak", "admin1": "İstanbul", "country": "Türkiye",
                     "country_code": "TR", "latitude": 41.11, "longitude": 29.02},
                ],
            },
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.akilli_yer_bul("maslak itü")
        self.assertEqual(sonuc["durum"], "cozuldu")
        self.assertEqual(sonuc["yontem"], "geocoding-dogrudan")
        self.assertEqual(sonuc["il"], "İstanbul")
        self.assertEqual(sonuc["ilce"], "Maslak")

        # Hem 'maslak itü' hem 'maslak' için geocoding çağrıldığını doğrula
        geocode_sorgulari = [
            c[1].get("name") for c in session.calls if "geocoding-api" in c[0]
        ]
        self.assertIn("maslak itü", geocode_sorgulari)
        self.assertIn("maslak", geocode_sorgulari)

    def test_katman3_hicbir_kelime_bulunamazsa_bulunamadi_doner(self):
        session = _AkilliAramaSession(geocode_sorgu_bazli={})  # her sorguda boş
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.akilli_yer_bul("tamamen anlamsiz bir sorgu xyzq")
        self.assertEqual(sonuc["durum"], "bulunamadi")

    def test_farkli_illerde_birden_fazla_aday_belirsiz_doner(self):
        session = _AkilliAramaSession(
            geocode_sonucu=[
                {"name": "Merkez", "admin1": "Konya", "country": "Türkiye",
                 "country_code": "TR", "latitude": 37.87, "longitude": 32.49},
                {"name": "Merkez", "admin1": "Sivas", "country": "Türkiye",
                 "country_code": "TR", "latitude": 39.75, "longitude": 37.02},
            ],
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.akilli_yer_bul("merkez mahallesi")
        self.assertEqual(sonuc["durum"], "belirsiz")
        self.assertEqual(len(sonuc["secenekler"]), 2)
        self.assertNotIn("il", sonuc)

    def test_hicbir_katman_cozemezse_bulunamadi_doner(self):
        session = _AkilliAramaSession(geocode_sonucu=[])
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.akilli_yer_bul("tamamen anlamsiz bir sorgu xyzq")
        self.assertEqual(sonuc["durum"], "bulunamadi")

    def test_bos_sorgu_bulunamadi_doner(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = _AkilliAramaSession()
        self.assertEqual(client.akilli_yer_bul("   ")["durum"], "bulunamadi")


class TestHavaDurumuAkilli(unittest.TestCase):
    """hava_durumu_akilli()'nin akilli_yer_bul() sonucunu gerçek hava
    durumu verisine çevirdiğini uçtan uca doğrular."""

    def test_mgm_uzerinden_cozulen_sorguda_tam_hava_durumu_doner(self):
        session = _AkilliAramaSession(
            merkezler_davranisi={
                ("istanbul", None): [
                    {"il": "İstanbul", "ilce": "Bakırköy", "istasyonId": 93401,
                     "enlem": 40.98, "boylam": 28.82}
                ],
            }
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.hava_durumu_akilli("istanbul")
        self.assertEqual(sonuc["durum"], "cozuldu")
        self.assertEqual(sonuc["yontem"], "il-eslesme")
        self.assertEqual(sonuc["sorgu"], "istanbul")
        self.assertEqual(sonuc["guncel"]["kaynak"], "mgm")
        self.assertIn("tahmin", sonuc)

    def test_dogrudan_koordinatla_cozulen_sorguda_sadece_guncel_doner(self):
        session = _AkilliAramaSession(
            geocode_sonucu=[
                {"name": "Maslak", "admin1": "İstanbul", "country": "Türkiye",
                 "country_code": "TR", "latitude": 41.11, "longitude": 29.02},
            ],
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.hava_durumu_akilli("maslak itü")
        self.assertEqual(sonuc["durum"], "cozuldu")
        self.assertEqual(sonuc["yontem"], "geocoding-dogrudan")
        self.assertEqual(sonuc["guncel"]["kaynak"], "open-meteo")
        self.assertEqual(sonuc["tahmin"], [])

    def test_belirsiz_durumda_hava_durumu_getirmeden_secenek_doner(self):
        session = _AkilliAramaSession(
            geocode_sonucu=[
                {"name": "Merkez", "admin1": "Konya", "country": "Türkiye",
                 "country_code": "TR", "latitude": 37.87, "longitude": 32.49},
                {"name": "Merkez", "admin1": "Sivas", "country": "Türkiye",
                 "country_code": "TR", "latitude": 39.75, "longitude": 37.02},
            ],
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.hava_durumu_akilli("merkez mahallesi")
        self.assertEqual(sonuc["durum"], "belirsiz")
        self.assertNotIn("guncel", sonuc)

    def test_cozulemezse_hata_firlatir(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = _AkilliAramaSession(geocode_sonucu=[])
        with self.assertRaises(MGMWeatherError):
            client.hava_durumu_akilli("tamamen anlamsiz xyzq")


class TestGuncelDurumDinamikTTL(unittest.TestCase):
    """MGM'nin ölçümlerinin saat başından birkaç dakika sonra düştüğü gözlemine
    göre dinamik TTL'in doğru hesaplandığını ve cache_ttl_seconds=0
    durumlarında devre dışı kaldığını doğrular.
    """

    @staticmethod
    def _sahte_simdi(dakika, saat=12):
        # Varsayılan saat=12 öğlen seçildi: varsayılan gece penceresinin tamamen dışında
        sahte = MagicMock()
        sahte.minute = dakika
        sahte.hour = saat
        return sahte

    def test_sicak_pencerede_kisa_ttl_doner(self):
        client = MGMWeather(cache_ttl_seconds=60)
        with patch("mgm_client._dt.datetime") as mock_dt:
            mock_dt.now.return_value = self._sahte_simdi(8)  # XX:08
            self.assertEqual(client._guncel_durum_dinamik_ttl(), client.guncel_sicak_ttl_saniye)

    def test_soguk_pencerede_uzun_ttl_doner(self):
        client = MGMWeather(cache_ttl_seconds=60)
        with patch("mgm_client._dt.datetime") as mock_dt:
            mock_dt.now.return_value = self._sahte_simdi(50)  # XX:50
            self.assertEqual(client._guncel_durum_dinamik_ttl(), client.guncel_soguk_ttl_saniye)
            mock_dt.now.return_value = self._sahte_simdi(3)  # yeni saat, pencere henüz açılmadı
            self.assertEqual(client._guncel_durum_dinamik_ttl(), client.guncel_soguk_ttl_saniye)

    def test_soguk_ttl_sicak_pencerenin_bitisini_asmaz(self):
        # XX:25'te en fazla 10 dk önceki (XX:15 sonrası) kayıt taze sayılır
        client = MGMWeather(cache_ttl_seconds=60)
        with patch("mgm_client._dt.datetime") as mock_dt:
            mock_dt.now.return_value = self._sahte_simdi(25)
            self.assertEqual(client._guncel_durum_dinamik_ttl(), 600)

    def test_pencere_sinirlari_dahildir(self):
        client = MGMWeather(cache_ttl_seconds=60)
        with patch("mgm_client._dt.datetime") as mock_dt:
            mock_dt.now.return_value = self._sahte_simdi(5)  # alt sınır
            self.assertEqual(client._guncel_durum_dinamik_ttl(), client.guncel_sicak_ttl_saniye)
            mock_dt.now.return_value = self._sahte_simdi(15)  # üst sınır
            self.assertEqual(client._guncel_durum_dinamik_ttl(), client.guncel_sicak_ttl_saniye)
            mock_dt.now.return_value = self._sahte_simdi(20)  # sınır dışı
            self.assertEqual(client._guncel_durum_dinamik_ttl(), 300)

    def test_cache_kapaliyken_dinamik_ttl_devre_disi(self):
        client = MGMWeather(cache_ttl_seconds=0)
        self.assertEqual(client._guncel_durum_dinamik_ttl(), 0)

    def test_ozellik_kapatilirsa_statik_ttl_doner(self):
        client = MGMWeather(cache_ttl_seconds=60, guncel_dinamik_ttl_aktif=False)
        self.assertEqual(client._guncel_durum_dinamik_ttl(), 60)

    def test_zaman_dilimi_cozulemezse_guvenle_statige_duser(self):
        client = MGMWeather(cache_ttl_seconds=60, guncel_zaman_dilimi="Gecersiz/Bolge")
        self.assertEqual(client._guncel_durum_dinamik_ttl(), 60)

    def test_gece_penceresinde_en_uzun_ttl_doner(self):
        client = MGMWeather(cache_ttl_seconds=60)
        with patch("mgm_client._dt.datetime") as mock_dt:
            # Saat 03:08, hem "sıcak pencere" dakikasında (8) hem gece
            # penceresinde (0-6). Gece önceliklidir.
            mock_dt.now.return_value = self._sahte_simdi(dakika=8, saat=3)
            self.assertEqual(client._guncel_durum_dinamik_ttl(), client.guncel_gece_ttl_saniye)

    def test_gece_penceresi_sinirlari_dahildir(self):
        client = MGMWeather(cache_ttl_seconds=60)
        with patch("mgm_client._dt.datetime") as mock_dt:
            mock_dt.now.return_value = self._sahte_simdi(dakika=40, saat=0)  # alt sınır
            self.assertEqual(client._guncel_durum_dinamik_ttl(), client.guncel_gece_ttl_saniye)
            mock_dt.now.return_value = self._sahte_simdi(dakika=40, saat=5)  # içeride
            self.assertEqual(client._guncel_durum_dinamik_ttl(), client.guncel_gece_ttl_saniye)
            mock_dt.now.return_value = self._sahte_simdi(dakika=50, saat=6)  # üst sınır, dışarıda
            self.assertEqual(client._guncel_durum_dinamik_ttl(), client.guncel_soguk_ttl_saniye)

    def test_gece_yarisini_saran_ozel_pencere_dogru_calisir(self):
        client = MGMWeather(
            cache_ttl_seconds=60, guncel_gece_baslangic_saat=22, guncel_gece_bitis_saat=6
        )
        with patch("mgm_client._dt.datetime") as mock_dt:
            mock_dt.now.return_value = self._sahte_simdi(dakika=40, saat=23)  # 22-06 içinde
            self.assertEqual(client._guncel_durum_dinamik_ttl(), client.guncel_gece_ttl_saniye)
            mock_dt.now.return_value = self._sahte_simdi(dakika=40, saat=2)  # 22-06 içinde
            self.assertEqual(client._guncel_durum_dinamik_ttl(), client.guncel_gece_ttl_saniye)
            mock_dt.now.return_value = self._sahte_simdi(dakika=50, saat=12)  # dışında
            self.assertEqual(client._guncel_durum_dinamik_ttl(), client.guncel_soguk_ttl_saniye)

    def test_guncel_durum_dinamik_ttlyi_gete_iletir(self):
        client = MGMWeather(cache_ttl_seconds=60, timeout=1, retry_total=0)
        client.session = _CountingSession(
            [{"sicaklik": 20.0, "hadiseKodu": "A", "veriZamani": "x"}]
        )
        with (
            patch.object(client, "_guncel_durum_dinamik_ttl", return_value=999),
            patch.object(client, "_get", wraps=client._get) as mock_get,
        ):
            client.guncel_durum(123)
            _, kwargs = mock_get.call_args
            self.assertEqual(kwargs.get("ttl_override"), 999)


class _SahteSaat:
    """time.time, time.monotonic ve _yerel_simdi'yi birlikte ilerletir."""

    def __init__(self, baslangic: str):
        self.ayarla(baslangic)

    def ayarla(self, zaman: str):
        self.simdi = _dt.datetime.fromisoformat(zaman + "+03:00")

    def __enter__(self):
        gercek_datetime = _dt.datetime
        saat = self

        class _SahteDatetime(gercek_datetime):
            @classmethod
            def now(cls, tz=None):
                return saat.simdi.astimezone(tz)

        self._yamalar = [
            patch("mgm_client._base.time.time", lambda: self.simdi.timestamp()),
            patch("mgm_client._base.time.monotonic", lambda: self.simdi.timestamp()),
            patch("mgm_client._dt.datetime", _SahteDatetime),
        ]
        for yama in self._yamalar:
            yama.start()
        return self

    def __exit__(self, *_):
        for yama in reversed(self._yamalar):
            yama.stop()


class TestCacheSaklamaOmru(unittest.TestCase):
    """Kayıtlar, çağrıya özel TTL dolana kadar gerçekten saklanır."""

    def _yukleyici(self):
        self.yukleme = 0

        def loader():
            self.yukleme += 1
            return {"n": self.yukleme}

        return loader

    def test_uzun_ttl_boyunca_bellekte_tekrar_yuklenmez(self):
        client = MGMWeather(cache_ttl_seconds=60)
        loader = self._yukleyici()
        with _SahteSaat("2026-12-28T12:00:00") as saat:
            for zaman in ("12:00:00", "12:10:00", "14:59:00"):
                saat.ayarla(f"2026-12-28T{zaman}")
                client._cached_get("a:b:mgm:k", loader, ttl_override=10800)
            self.assertEqual(self.yukleme, 1)
            saat.ayarla("2026-12-28T15:10:00")  # TTL + SWR doldu
            client._cached_get("a:b:mgm:k", loader, ttl_override=10800)
            self.assertEqual(self.yukleme, 2)

    def test_redise_ttl_ve_swr_toplamiyla_yazilir(self):
        for lkg_aktif in (True, False):
            with self.subTest(lkg_aktif=lkg_aktif):
                redis_client = MagicMock()
                redis_client.get.return_value = None
                client = MGMWeather(
                    cache_ttl_seconds=60, redis_client=redis_client, lkg_aktif=lkg_aktif
                )
                client._cached_get("a:b:mgm:k", self._yukleyici(), ttl_override=1800)
                yazan = redis_client.pipeline.return_value if lkg_aktif else redis_client
                self.assertEqual(yazan.setex.call_args_list[0].args[1], 1800 + 300)

    def test_ttl_verilmezse_statik_omur_kullanilir(self):
        redis_client = MagicMock()
        redis_client.get.return_value = None
        client = MGMWeather(cache_ttl_seconds=60, redis_client=redis_client, lkg_aktif=False)
        client._cached_get("a:b:mgm:k", self._yukleyici())
        self.assertEqual(redis_client.setex.call_args.args[1], 360)

    def _guncel_istek_sayilari(self, zamanlar):
        client = MGMWeather(timeout=1, retry_total=0)
        client.session = _CountingSession([{"sicaklik": 20.0, "hadiseKodu": "A"}])

        # SWR yenilemesini eşzamanlı çalıştır ki sayım deterministik olsun
        def _hemen(key, loader, omur=None):
            client._cache_set(key, loader(), omur)
            client._renew_release(key)

        sayilar = []
        with (
            patch.object(client, "_arka_planda_yenile", _hemen),
            _SahteSaat(f"2026-12-28T{zamanlar[0]}") as saat,
        ):
            for zaman in zamanlar:
                saat.ayarla(f"2026-12-28T{zaman}")
                client.guncel_durum(1)
                sayilar.append(client.session.calls)
        return sayilar

    def test_guncel_durum_saat_ortasinda_tekrar_cekilmez(self):
        self.assertEqual(
            self._guncel_istek_sayilari(["14:16:00", "14:25:00", "14:40:00", "14:45:00"]), [1, 1, 1, 1]
        )

    def test_guncel_durum_yeni_olcum_penceresinden_sonra_eski_kaydi_taze_saymaz(self):
        # 14:04'teki kayıt 30 dk'dan genç olsa da 14:20'de yenilenmeli
        self.assertEqual(self._guncel_istek_sayilari(["14:04:00", "14:20:00"]), [1, 2])

    def test_gunluk_tahmin_gece_yarisindan_sonra_yeniden_cekilir(self):
        client = MGMWeather(timeout=1, retry_total=0)
        client.session = _CountingSession(_gunluk_tahmin_yaniti("2026-12-29"))
        with _SahteSaat("2026-12-28T23:50:00") as saat:
            self.assertEqual(client.gunluk_tahmin(1)[0]["tarih"], "2026-12-28")
            saat.ayarla("2026-12-29T00:05:00")
            # Yanıt değişmese de geçmiş gün listeden düşer
            self.assertEqual(client.gunluk_tahmin(1)[0]["tarih"], "2026-12-29")
            self.assertEqual(client.session.calls, 2)
            saat.ayarla("2026-12-29T02:30:00")  # UTC'de hâlâ 28 Aralık
            self.assertEqual(client.gunluk_tahmin(1)[0]["tarih"], "2026-12-29")
            self.assertEqual(client.session.calls, 2)

    def test_gun_bilgisi_mgmye_gonderilmez(self):
        client = MGMWeather(timeout=1, retry_total=0)
        client.session = MagicMock()
        client.session.get.return_value = _DummyResponse(_gunluk_tahmin_yaniti("2099-01-01"))
        client.gunluk_tahmin(1)
        self.assertEqual(client.session.get.call_args.kwargs["params"], {"istno": 1})

    def test_zaman_dilimi_cozulemezse_tahmin_yine_calisir(self):
        client = MGMWeather(timeout=1, retry_total=0, guncel_zaman_dilimi="Gecersiz/Bolge")
        client.session = _CountingSession(_gunluk_tahmin_yaniti("2099-01-01"))
        self.assertEqual(len(client.gunluk_tahmin(1)), 6)


class TestTahminGunleriVeIstasyonlari(unittest.TestCase):
    """MGM'nin tahmin yanıt biçimi: gün tarihleri, ayrı istasyon numaraları
    ve -9999 ile işaretlenen eksik değerler."""

    def _client(self, yanit):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = _CountingSession(yanit)
        return client

    def test_tarihler_mgmnin_tarih_alanindan_gelir(self):
        client = self._client(_gunluk_tahmin_yaniti("2026-12-29"))
        with _SahteSaat("2026-12-28T12:00:00"):
            gunler = client.gunluk_tahmin(1)
        self.assertEqual(
            [(g["tarih"], g["enYuksek"]) for g in gunler],
            [(f"2026-12-{28 + i}", 10 + i) for i in range(4)] + [("2027-01-01", 14), ("2027-01-02", 15)],
        )

    def test_bugunun_tahmini_yoksa_liste_yarindan_baslar(self):
        # Gun1 yarındır; bugün diye etiketlenmemeli
        client = self._client(_gunluk_tahmin_yaniti("2026-12-29", gun0=False))
        with _SahteSaat("2026-12-28T20:00:00"):
            gunler = client.gunluk_tahmin(1)
        self.assertEqual((gunler[0]["tarih"], gunler[0]["enYuksek"]), ("2026-12-29", 11))
        self.assertEqual(len(gunler), 5)

    def test_tumu_gecmis_tahmin_hata_verir(self):
        client = self._client(_gunluk_tahmin_yaniti("2026-12-01"))
        with _SahteSaat("2026-12-28T12:00:00"), self.assertRaises(MGMWeatherError):
            client.gunluk_tahmin(1)

    def test_eksik_degerler_none_olur(self):
        client = self._client(
            [{"sicaklik": -9999, "nem": 45, "yagis00Now": -9999.0, "ruzgarHiz": 0,
              "hadiseKodu": "-9999", "denizeIndirgenmisBasinc": 1023.1}]
        )
        durum = client.guncel_durum(90601)
        self.assertIsNone(durum["sicaklik"])
        self.assertIsNone(durum["yagis"])
        self.assertIsNone(durum["durum"])
        self.assertEqual((durum["nem"], durum["ruzgarHizi"], durum["denizSeviyesiBasinc"]), (45, 0, 1023.1))

    def test_tahmin_istasyon_id_onceligi(self):
        self.assertEqual(
            MGMWeather.tahmin_istasyon_id({"merkezId": 90609, "gunlukTahminIstNo": 90601}), 90601
        )
        self.assertEqual(
            MGMWeather.tahmin_istasyon_id({"merkezId": 90609, "gunlukTahminIstNo": None}), 90609
        )

    def test_saatlik_istasyon_ilcede_yoksa_il_merkezinden_gelir(self):
        client = self._client(
            [
                {"il": "Muğla", "ilPlaka": 48, "saatlikTahminIstNo": 17292},
                {"il": "İzmir", "ilPlaka": 35, "saatlikTahminIstNo": 17220},
            ]
        )
        self.assertEqual(client.saatlik_istasyon_id({"il": "İZMİR", "saatlikTahminIstNo": None}), 17220)
        self.assertEqual(client.saatlik_istasyon_id({"il": "İzmir", "saatlikTahminIstNo": 17060}), 17060)
        with self.assertRaises(MGMWeatherError):
            client.saatlik_istasyon_id({"il": "Atlantis"})

    def test_saatlik_tahmin_duzenlenir(self):
        client = self._client(
            [{"baslangicZamani": "2026-12-28T12:00:00.000Z", "istNo": 17220, "merkez": "IZMIR",
              "tahmin": [{"tarih": "2026-12-28T18:00:00.000Z", "hadise": "SY", "sicaklik": 15,
                          "hissedilenSicaklik": -9999, "nem": 80, "ruzgarYonu": 90,
                          "ruzgarHizi": 11, "maksimumRuzgarHizi": 25}]}]
        )
        self.assertEqual(
            client.saatlik_tahmin(17220),
            [{"zaman": "2026-12-28T18:00:00+03:00", "sicaklik": 15, "hissedilenSicaklik": None,
              "nem": 80, "ruzgarHizi": 11, "maksimumRuzgarHizi": 25, "ruzgarYonu": 90,
              "durumKodu": "SY", "durum": "Sağanak Yağışlı"}],
        )
        self.assertEqual(self._client([]).saatlik_tahmin(1), [])

    def test_hava_durumu_tahmini_dogru_istasyondan_ister(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        istasyon = {"il": "Ankara", "ilce": "Mamak", "merkezId": 90609, "gunlukTahminIstNo": 90601}
        with (
            patch.object(client, "ilce_istasyonu", return_value=istasyon),
            patch.object(client, "guncel_durum_yedekli", return_value={}) as guncel,
            patch.object(client, "gunluk_tahmin", return_value=[]) as gunluk,
        ):
            client.hava_durumu("Ankara", "Mamak")
        self.assertEqual(guncel.call_args.args[0], 90609)
        gunluk.assert_called_once_with(90601)


class TestTahminAyriTTL(unittest.TestCase):
    """gunluk_tahmin()/saatlik_tahmin()'in guncel_durum()'dan ayrı, daha
    uzun bir statik TTL (tahmin_ttl_saniye) kullandığını ve
    cache_ttl_seconds=0 ile cache tamamen kapatıldığında bu ayrı TTL'in
    de devre dışı kaldığını (test uyumluluğu için kritik) doğrular."""

    def test_gunluk_tahmin_ayri_ttl_ile_gete_iletir(self):
        client = MGMWeather(cache_ttl_seconds=60, tahmin_ttl_saniye=12345, timeout=1, retry_total=0)
        client.session = _CountingSession(_gunluk_tahmin_yaniti("2099-01-01"))
        with patch.object(client, "_get", wraps=client._get) as mock_get:
            client.gunluk_tahmin(123)
            _, kwargs = mock_get.call_args
            self.assertEqual(kwargs.get("ttl_override"), 12345)

    def test_saatlik_tahmin_ayri_ttl_ile_gete_iletir(self):
        client = MGMWeather(cache_ttl_seconds=60, tahmin_ttl_saniye=12345, timeout=1, retry_total=0)
        client.session = _CountingSession([])
        with patch.object(client, "_get", wraps=client._get) as mock_get:
            client.saatlik_tahmin(123)
            _, kwargs = mock_get.call_args
            self.assertEqual(kwargs.get("ttl_override"), 12345)

    def test_cache_kapaliyken_tahmin_ttli_de_kapanir(self):
        # Kritik regresyon: cache_ttl_seconds=0 birçok testte "cache'i
        # kapat" niyetiyle kullanılıyor, tahmin_ttl_saniye'nin kendi
        # varsayılanı (10800) bu niyeti ezmemeli.
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        self.assertEqual(client._tahmin_ttl(), 0)


class _YolSession:
    """URL'nin son bölümüne göre yanıt veren sahte oturum. Exception verilirse
    fırlatır."""

    def __init__(self, yanitlar: dict[str, Any]):
        self.yanitlar = yanitlar
        self.calls: list[tuple[str, dict]] = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs.get("params") or {}))
        for son, yanit in self.yanitlar.items():
            if url.endswith(son):
                if isinstance(yanit, Exception):
                    raise yanit
                return _DummyResponse(yanit)
        raise AssertionError(f"Beklenmeyen istek: {url}")


_ILCE_KATALOGU = [
    {"merkezId": 93302, "ilPlaka": 33, "il": "Mersin", "ilce": "Erdemli", "enlem": 36.605, "boylam": 34.308},
    {"merkezId": 93308, "ilPlaka": 33, "il": "Mersin", "ilce": "Mut", "enlem": 36.645, "boylam": 33.437},
    {"merkezId": 95301, "ilPlaka": 53, "il": "Rize", "ilce": "Rize Merkez", "enlem": 41.04, "boylam": 40.501},
    {"merkezId": 90107, "ilPlaka": 1, "il": "Adana", "ilce": "Çukurova", "enlem": 0, "boylam": 0},
]


def _meteouyari(kimlik, baslangic="2026-12-27T09:00:00.000Z", **ilceler):
    """meteoalarm/{today,tomorrow} öğesi. MGM boş seviyelerin `text`ini vermez."""
    seviyeler = ("yellow", "orange", "red")
    return {
        "_id": kimlik,
        "alertNo": 2026122604,
        "text": {s: f"{s} açıklaması" for s in seviyeler if ilceler.get(s)},
        "weather": {s: ["thunderstorm", "snow"] if ilceler.get(s) else [] for s in seviyeler},
        "towns": {s: ilceler.get(s, []) for s in seviyeler},
        "begin": baslangic,
        "end": "2026-12-28T00:00:00.000Z",
        "insertDate": "2026-12-26T08:24:32.682Z",
    }


class TestUyarilar(unittest.TestCase):
    """uyarilar(): MGM MeteoUyarı yanıtının il/ilçe bazında düzenlenmesi."""

    def _client(self, bugun=(), yarin=(), katalog=None):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = _YolSession(
            {
                "/meteoalarm/today": list(bugun),
                "/meteoalarm/tomorrow": list(yarin),
                "/meteoalarm/towns": _ILCE_KATALOGU if katalog is None else katalog,
            }
        )
        return client

    def test_uyari_yoksa_yesil_ve_bos_liste(self):
        self.assertEqual(
            self._client().uyarilar(),
            {"enYuksekSeviye": "yesil", "uyarilar": [], "kaynak": "mgm-meteouyari"},
        )

    def test_uyari_alanlari_duzenlenir(self):
        sonuc = self._client(yarin=[_meteouyari("a1", yellow=[93302])]).uyarilar()
        self.assertEqual(sonuc["enYuksekSeviye"], "sari")
        self.assertEqual(
            sonuc["uyarilar"],
            [
                {
                    "id": "a1",
                    "no": 2026122604,
                    "seviye": "sari",
                    "seviyeKodu": 1,
                    "hadiseler": [
                        {"kod": "thunderstorm", "ad": "Gökgürültülü Sağanak Yağış"},
                        {"kod": "snow", "ad": "Kar"},
                    ],
                    "aciklama": "yellow açıklaması",
                    "baslangic": "2026-12-27T09:00:00.000Z",
                    "bitis": "2026-12-28T00:00:00.000Z",
                    "gunler": ["yarin"],
                    "ilceler": [{"merkezId": 93302, "il": "Mersin", "ilce": "Erdemli"}],
                }
            ],
        )

    def test_iki_gunu_kapsayan_uyari_tek_oge_olur(self):
        uyari = _meteouyari("a1", yellow=[93302])
        sonuc = self._client(bugun=[uyari], yarin=[uyari]).uyarilar()
        self.assertEqual([u["gunler"] for u in sonuc["uyarilar"]], [["bugun", "yarin"]])

    def test_seviyeler_ayrilir_ve_agirdan_hafife_siralanir(self):
        client = self._client(
            bugun=[_meteouyari("a1", yellow=[93302], red=[95301]), _meteouyari("a2", orange=[93308])]
        )
        self.assertEqual(
            [(u["id"], u["seviye"]) for u in client.uyarilar()["uyarilar"]],
            [("a1", "kirmizi"), ("a2", "turuncu"), ("a1", "sari")],
        )

    def test_il_ve_ilce_filtresi(self):
        client = self._client(bugun=[_meteouyari("a1", yellow=[93302, 93308], red=[95301])])
        mersin = client.uyarilar("mersin")["uyarilar"]
        self.assertEqual([i["ilce"] for i in mersin[0]["ilceler"]], ["Erdemli", "Mut"])
        self.assertEqual(len(mersin), 1)
        self.assertEqual(
            [i["ilce"] for i in client.uyarilar("Mersin", "mut")["uyarilar"][0]["ilceler"]], ["Mut"]
        )
        for ad in ("Merkez", "Rize", "Rize Merkez"):
            self.assertEqual(client.uyarilar("Rize", ad)["enYuksekSeviye"], "kirmizi")
        self.assertEqual(client.uyarilar("Adana")["uyarilar"], [])

    def test_bilinmeyen_yer_hata_verir(self):
        client = self._client()
        with self.assertRaises(MGMYerBulunamadiError):
            client.uyarilar("Atlantis")
        with self.assertRaises(MGMYerBulunamadiError):
            client.uyarilar("Mersin", "Atlantis")

    def test_ilce_katalogu_cokerse_uyari_yine_doner(self):
        client = self._client(
            bugun=[_meteouyari("a1", red=[95301, 93302])], katalog=requests.ConnectionError("x")
        )
        sonuc = client.uyarilar("Rize")
        self.assertEqual(
            sonuc["uyarilar"][0]["ilceler"], [{"merkezId": 95301, "il": None, "ilce": None}]
        )
        with self.assertRaises(MGMWeatherError):
            client.uyarilar("Rize", "Merkez")

    def test_mgm_hatasi_uyari_yok_gibi_gosterilmez(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = _YolSession(
            {
                "/meteoalarm/towns": _ILCE_KATALOGU,
                "/meteoalarm/today": [],
                "/meteoalarm/tomorrow": requests.ConnectionError("x"),
            }
        )
        with self.assertRaises(MGMWeatherError):
            client.uyarilar()


class _KonumSession:
    """/konum için gereken tüm dış servisleri (Nominatim ters geocoding,
    MGM merkezler/sondurumlar/tahminler, Open-Meteo current) tek bir
    sahte oturumda birleştirir."""

    def __init__(self, nominatim_adres=None, merkezler_davranisi=None, nominatim_hata=False):
        self.nominatim_adres = nominatim_adres  # None -> adres bulunamadı
        self.nominatim_hata = nominatim_hata  # True -> Nominatim'e bağlanılamadı
        self.merkezler_davranisi = merkezler_davranisi or {}
        self.calls: list[tuple] = []

    def get(self, url, params=None, headers=None, **kwargs):
        params = dict(params or {})
        self.calls.append((url, params))
        if "nominatim.openstreetmap.org" in url:
            if self.nominatim_hata:
                raise requests.ConnectionError("Nominatim'e ulaşılamadı (simülasyon)")
            if self.nominatim_adres is None:
                return _DummyResponse({})  # address alanı yok
            return _DummyResponse({"address": self.nominatim_adres})
        if "merkezler" in url:
            anahtar = (params.get("il"), params.get("ilce"))
            return _DummyResponse(self.merkezler_davranisi.get(anahtar, []))
        if "sondurumlar" in url:
            return _DummyResponse([{"sicaklik": 20.0, "hadiseKodu": "A", "veriZamani": "x"}])
        if "tahminler/gunluk" in url:
            return _DummyResponse([])
        if "sunrise-sunset" in url:
            return _DummyResponse(
                {"results": {"sunrise": "2026-08-15T03:00:00+00:00", "sunset": "2026-08-15T16:00:00+00:00"}}
            )
        if "api.open-meteo.com" in url:
            return _DummyResponse(_open_meteo_basarili_yuk())
        raise AssertionError(f"Beklenmeyen URL: {url} params={params}")


class TestKonumCozumleyici(unittest.TestCase):
    """hava_durumu_konum()'un Nominatim -> MGM -> Open-Meteo zincirini
    doğru sırayla denediğini doğrular."""

    def test_nominatim_mgmde_bulunan_ilceyi_dogru_cozer(self):
        session = _KonumSession(
            nominatim_adres={"state": "İstanbul", "county": "Kadıköy"},
            merkezler_davranisi={
                ("istanbul", "kadikoy"): [
                    {"il": "İstanbul", "ilce": "Kadıköy", "istasyonId": 93409,
                     "enlem": 40.99, "boylam": 29.02}
                ],
            },
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.hava_durumu_konum(40.99, 29.02)
        self.assertEqual(sonuc["durum"], "cozuldu")
        self.assertEqual(sonuc["yontem"], "nominatim-mgm")
        self.assertEqual(sonuc["il"], "İstanbul")
        self.assertEqual(sonuc["ilce"], "Kadıköy")
        self.assertEqual(sonuc["guncel"]["kaynak"], "mgm")

    def test_ilce_alani_farkli_isimde_gelse_de_denenir(self):
        # Nominatim bazı bölgelerde 'county' yerine 'town'/'suburb' gibi
        # farklı alan adları kullanabiliyor, hepsi sırayla denenmeli.
        session = _KonumSession(
            nominatim_adres={"state": "İstanbul", "town": "Beşiktaş"},
            merkezler_davranisi={
                ("istanbul", "besiktas"): [
                    {"il": "İstanbul", "ilce": "Beşiktaş", "istasyonId": 93410,
                     "enlem": 41.04, "boylam": 29.01}
                ],
            },
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.hava_durumu_konum(41.04, 29.01)
        self.assertEqual(sonuc["yontem"], "nominatim-mgm")
        self.assertEqual(sonuc["ilce"], "Beşiktaş")

    def test_mgmde_olmayan_ilce_dogrudan_open_meteoya_duser(self):
        # Nominatim "Maslak" diyor ama MGM böyle bir ilçe tanımıyor.
        session = _KonumSession(
            nominatim_adres={"state": "İstanbul", "suburb": "Maslak"},
            merkezler_davranisi={},  # MGM boş dönüyor
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.hava_durumu_konum(41.11, 29.02)
        self.assertEqual(sonuc["durum"], "cozuldu")
        self.assertEqual(sonuc["yontem"], "nominatim-open-meteo")
        self.assertEqual(sonuc["guncel"]["kaynak"], "open-meteo")
        self.assertEqual(sonuc["tahmin"], [])
        self.assertEqual(sonuc["il"], "İstanbul")
        self.assertEqual(sonuc["ilce"], "Maslak")

    def test_nominatim_adres_bulamazsa_dogrudan_open_meteoya_duser(self):
        session = _KonumSession(nominatim_adres=None)  # deniz ortası vb.
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.hava_durumu_konum(36.0, 30.0)
        self.assertEqual(sonuc["yontem"], "open-meteo-dogrudan")
        self.assertIsNone(sonuc["il"])
        self.assertEqual(sonuc["guncel"]["kaynak"], "open-meteo")

    def test_nominatim_cokerse_mgm_denenmeden_open_meteoya_duser(self):
        session = _KonumSession(nominatim_hata=True)
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.hava_durumu_konum(41.0, 29.0)
        self.assertEqual(sonuc["yontem"], "open-meteo-dogrudan")
        # MGM'ye hiç merkezler isteği atılmamış olmalı
        self.assertFalse(any("merkezler" in u for u, _ in session.calls))

    def test_il_mgmnin_81_il_listesiyle_eslesmezse_open_meteoya_duser(self):
        # Nominatim yurt dışı bir il adı dönerse (örn. sınır ötesi bir
        # koordinat), 81 il listesiyle eşleşmez. Nominatim yine de bir
        # adres bulduğu için yontem "nominatim-open-meteo" olur (Nominatim
        # hiç adres bulamadığı "open-meteo-dogrudan" durumundan bilinçli
        # olarak ayrı tutuluyor, hangisinin olduğu debug için faydalı).
        session = _KonumSession(nominatim_adres={"state": "Attiki", "county": "Athens"})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.hava_durumu_konum(37.98, 23.72)
        self.assertEqual(sonuc["yontem"], "nominatim-open-meteo")
        self.assertEqual(sonuc["guncel"]["kaynak"], "open-meteo")

    def test_nominatim_user_agent_gonderilir(self):
        session = _KonumSession(nominatim_adres=None)
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session
        client._nominatim_ters_geocode(41.0, 29.0)
        # get() çağrısına headers kwarg'ı olarak User-Agent geçirilmiş mi
        # kontrol etmek için session.get'i sarmalayalım
        orijinal_get = session.get
        cagrilar = []

        def sarmalayici(url, params=None, headers=None, **kwargs):
            cagrilar.append(headers)
            return orijinal_get(url, params=params, headers=headers, **kwargs)

        session.get = sarmalayici
        client2 = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client2.session = session
        client2._nominatim_ters_geocode(42.0, 30.0)
        self.assertTrue(any(h and "User-Agent" in h for h in cagrilar))

    # --- Nominatim cache: koordinat yuvarlama + "adres yok" sonucu ---

    _ADRES: ClassVar[dict[str, str]] = {"state": "İstanbul", "county": "Kadıköy"}

    def _nominatim_istemci(self, adres):
        session = _KonumSession(nominatim_adres=adres)
        client = MGMWeather(cache_ttl_seconds=60, timeout=1, retry_total=0)
        client.session = session
        return client, session

    @staticmethod
    def _nominatim_istekleri(session):
        return [params for url, params in session.calls if "nominatim.openstreetmap.org" in url]

    def test_gps_titremesi_ayni_cache_kaydina_duser(self):
        # Telefon aynı yerde dururken 5.-7. ondalıkta oynar; ham float anahtarla
        # her istek Nominatim'e (saniyede 1 istek politikasına rağmen) giderdi.
        client, session = self._nominatim_istemci(self._ADRES)

        for enlem, boylam in [(40.99012, 29.02034), (40.99017, 29.02031), (40.99009, 29.02038)]:
            self.assertEqual(client._nominatim_ters_geocode(enlem, boylam), self._ADRES)

        self.assertEqual(len(self._nominatim_istekleri(session)), 1)

    def test_nominatime_yuvarlanmis_koordinat_sorulur(self):
        client, session = self._nominatim_istemci(self._ADRES)

        client._nominatim_ters_geocode(40.99012, 29.02034)

        (params,) = self._nominatim_istekleri(session)
        self.assertEqual((params["lat"], params["lon"]), (40.99, 29.02))

    def test_yaklasik_1_km_uzaktaki_noktalar_ayri_kaydedilir(self):
        # Aşırı yuvarlamaya karşı koruma: 0.009° ≈ 1 km, farklı hücreler olmalı.
        client, session = self._nominatim_istemci(self._ADRES)

        client._nominatim_ters_geocode(40.990, 29.020)
        client._nominatim_ters_geocode(40.999, 29.020)

        self.assertEqual(len(self._nominatim_istekleri(session)), 2)

    def test_eksi_sifir_ile_arti_sifir_ayni_anahtara_duser(self):
        # round(-0.0004, 3) == -0.0 ve json'da "0.0"dan farklı serileşirdi.
        client, session = self._nominatim_istemci(self._ADRES)

        client._nominatim_ters_geocode(-0.0004, 10.0)
        client._nominatim_ters_geocode(0.0004, 10.0)

        istekler = self._nominatim_istekleri(session)
        self.assertEqual(len(istekler), 1)
        self.assertEqual(str(istekler[0]["lat"]), "0.0")  # "-0.0" değil

    def test_adres_bulunamayinca_cache_acikken_de_none_doner(self):
        # Eskiden cache açıkken None yazılmaya çalışılır ve MGMWeatherError
        # fırlardı (cache kapalıyken None dönerdi): docstring ile çelişiyordu.
        client, _ = self._nominatim_istemci(None)

        self.assertIsNone(client._nominatim_ters_geocode(38.5, 24.0))

    def test_adres_bulunamayan_koordinat_cache_lenir(self):
        client, session = self._nominatim_istemci(None)

        for _ in range(3):
            client._nominatim_ters_geocode(38.5, 24.0)

        self.assertEqual(len(self._nominatim_istekleri(session)), 1)

    def test_konum_akisinda_deniz_koordinati_tekrar_sorulmaz(self):
        client, session = self._nominatim_istemci(None)

        for _ in range(3):
            sonuc = client.hava_durumu_konum(38.5, 24.0)

        self.assertEqual(sonuc["yontem"], "open-meteo-dogrudan")
        self.assertEqual(len(self._nominatim_istekleri(session)), 1)

    def test_nominatim_hatasi_cache_lenmez_sonraki_istek_tekrar_dener(self):
        # Geçici bir kesinti kalıcı "adres yok" olarak cache'e girmemeli.
        client, session = self._nominatim_istemci(self._ADRES)
        session.nominatim_hata = True
        with self.assertRaises(MGMWeatherError):
            client._nominatim_ters_geocode(40.99, 29.02)

        session.nominatim_hata = False
        self.assertEqual(client._nominatim_ters_geocode(40.99, 29.02), self._ADRES)


class TestPrometheusMetrikleri(unittest.TestCase):
    """_cached_get()'in hit/stale_hit/miss dallarının Prometheus
    sayacını (CACHE_SONUC_SAYAC) doğru artırdığını doğrular. Sayaç
    modül seviyesinde global registry'de yaşadığı için testler arası
    sızıntıyı önlemek adına her testte önce/sonra farkına bakılır,
    mutlak değere değil."""

    @staticmethod
    def _sayac(etiket: str) -> float:
        return CACHE_SONUC_SAYAC.labels(sonuc=etiket)._value.get()

    def test_ilk_cagri_miss_ikinci_cagri_hit_artirir(self):
        session = _CountingSession([{"il": "Ankara"}])
        client = MGMWeather(cache_ttl_seconds=60, timeout=1, retry_total=0)
        client.session = session

        miss_once = self._sayac("miss")
        hit_once = self._sayac("hit")

        client._get("merkezler", {"il": "ankara"})
        self.assertEqual(self._sayac("miss"), miss_once + 1)
        self.assertEqual(self._sayac("hit"), hit_once)

        client._get("merkezler", {"il": "ankara"})
        self.assertEqual(self._sayac("miss"), miss_once + 1)  # değişmedi
        self.assertEqual(self._sayac("hit"), hit_once + 1)

    def test_stale_pencerede_stale_hit_artirir(self):
        session = _CountingSession([{"il": "Ankara"}])
        client = MGMWeather(
            cache_ttl_seconds=1,
            stale_while_revalidate_seconds=60,
            timeout=1,
            retry_total=0,
        )
        client.session = session

        client._get("merkezler", {"il": "ankara"})  # miss + yaz
        time.sleep(1.2)  # ttl geçsin, stale pencereye düşsün

        stale_once = self._sayac("stale_hit")
        client._get("merkezler", {"il": "ankara"})
        self.assertEqual(self._sayac("stale_hit"), stale_once + 1)


class _SondurumSession:
    """Yol bazlı (path -> yanıt) çok basit sahte oturum. sondurumlar/*,
    merkezler/iller gibi tek-endpoint testleri için."""

    def __init__(self, path_yanitlari: dict[str, object]):
        self.path_yanitlari = path_yanitlari
        self.calls: list[tuple] = []

    def get(self, url, params=None, **kwargs):
        self.calls.append((url, dict(params or {})))
        for path, yanit in self.path_yanitlari.items():
            if path in url:
                return _DummyResponse(yanit)
        raise AssertionError(f"Beklenmeyen URL: {url}")


class TestSonDurumlarAilesi(unittest.TestCase):
    """en_dusuk/en_yuksek_sicakliklar, toplam_yagislar, kar_kalinliklari,
    son_gozlemler. Bu ailede canlı testte gerçek bir hata bulunmuştu
    (kar_kalinliklari'ye yanlışlıkla istAd filtresi kopyalanmıştı,
    kaynak JS'te böyle bir filtre yoktu, tüm kayıtlar sessizce
    siliniyordu) - bu sınıf o regresyonu bir daha yakalar."""

    def test_en_dusuk_sicakliklar_dogru_tarih_servisini_kullanir(self):
        session = _SondurumSession({
            "minimumMaxTarih": ["2026-01-10T18:00:00"],
            "sondurumlar/endusuk": [{"il": "Ardahan", "istAd": "ARDAHAN", "deger": -5.2}],
        })
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.en_dusuk_sicakliklar()
        self.assertEqual(sonuc["tarih"], "2026-01-10")
        self.assertEqual(len(sonuc["kayitlar"]), 1)
        # minimumMaxTarih çağrıldı, maximumMaxTarih çağrılmadı
        self.assertTrue(any("minimumMaxTarih" in u for u, _ in session.calls))
        self.assertFalse(any("maximumMaxTarih" in u for u, _ in session.calls))

    def test_en_yuksek_sicakliklar_ayri_tarih_servisini_kullanir(self):
        # Regresyon: en_yuksek yanlışlıkla minimumMaxTarih kullanıyordu,
        # bu da maximumMaxTarih'in verdiği farklı tarihi görmezden geliyordu
        session = _SondurumSession({
            "maximumMaxTarih": ["2026-01-09T18:00:00"],
            "sondurumlar/enyuksek": [{"il": "Şırnak", "istAd": "SIRNAK", "deger": 41.0}],
        })
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.en_yuksek_sicakliklar()
        self.assertEqual(sonuc["tarih"], "2026-01-09")
        self.assertEqual(len(sonuc["kayitlar"]), 1)
        self.assertTrue(any("maximumMaxTarih" in u for u, _ in session.calls))
        self.assertFalse(any("minimumMaxTarih" in u for u, _ in session.calls))

    def test_toplam_yagislar_yagis_max_tarih_servisini_kullanir(self):
        session = _SondurumSession({
            "yagisMaxTarih": ["2026-08-28T06:00:00"],
            "sondurumlar/toplamyagis": [{"il": "Rize", "istAd": "RIZE", "deger": 45.2}],
        })
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.toplam_yagislar()
        self.assertEqual(sonuc["tarih"], "2026-08-28")
        self.assertEqual(len(sonuc["kayitlar"]), 1)

    def test_en_dusuk_sicakliklar_istadi_olmayan_kayitlari_filtreler(self):
        session = _SondurumSession({
            "minimumMaxTarih": ["2026-01-10T18:00:00"],
            "sondurumlar/endusuk": [
                {"il": "Ardahan", "istAd": "ARDAHAN", "deger": -5.2},
                {"il": None, "istAd": None, "deger": None},
            ],
        })
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.en_dusuk_sicakliklar()
        self.assertEqual(len(sonuc["kayitlar"]), 1)

    def test_kar_kalinliklari_istad_filtresi_UYGULAMAZ(self):
        # Regresyon testi: kaynak karkalinlik.js'te istAd filtresi YOK
        # (yalnızca görüntüde ng-show var, veri dizisi filtrelenmiyor).
        # Önceki bir sürüm yanlışlıkla bu filtreyi eklemişti ve
        # sondurumlar/kar'ın alan adı farklıysa TÜM kayıtları sessizce
        # siliyordu. Bu test, istAd alanı olmayan kayıtların da
        # kaybolmadığını doğrular.
        session = _SondurumSession({
            "sondurumlar/kar": [
                {"il": "Erzurum", "istAd": "PALANDÖKEN", "karYukseklik": 35},
                {"il": "Bursa", "istAd": None, "karYukseklik": 12},  # istAd yok, yine de kalmalı
            ],
        })
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.kar_kalinliklari()
        self.assertEqual(len(sonuc["kayitlar"]), 2)  # HİÇBİRİ filtrelenmemeli

    def test_kar_kalinliklari_tarih_parametresi_gondermez(self):
        session = _SondurumSession({"sondurumlar/kar": []})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        client.kar_kalinliklari()
        self.assertEqual(len(session.calls), 1)  # tek çağrı, tarih servisi yok
        _, params = session.calls[0]
        self.assertNotIn("tarih", params)

    def test_son_gozlemler_il_adini_dogru_esler(self):
        session = _SondurumSession({
            "merkezler/iller": [{"sondurumIstNo": 17130, "ilPlaka": 34}],
            "sondurumlar/ilmerkezleri": [{"istNo": 17130, "sicaklik": 24.5}],
        })
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.son_gozlemler()
        self.assertEqual(sonuc["kayitlar"][0]["il"], "İstanbul")
        self.assertNotIn("_uyari", sonuc)

    def test_son_gozlemler_eslesme_basarisizsa_uyari_ekler(self):
        # merkezler/iller'in alan adları beklenenden farklıysa (MGM
        # değiştirdiyse) sessizce "il": null yazıp geçmemeli
        session = _SondurumSession({
            "merkezler/iller": [{"bilinmeyenAlan": 17130}],
            "sondurumlar/ilmerkezleri": [{"istNo": 17130, "sicaklik": 24.5}],
        })
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.son_gozlemler()
        self.assertIsNone(sonuc["kayitlar"][0]["il"])
        self.assertIn("_uyari", sonuc)


class TestAkilliOzet(unittest.TestCase):
    """akilli_ozet: hava_durumu()'nun döndürdüğü güncel durum + 5 günlük
    tahmini kural tabanlı (rule-based) doğal dil üretimiyle Türkçe özete
    çevirir (öne çıkan noktalar, uyarılar, sıcaklık trendi)."""

    _HAVA_DURUMU_ORNEK: ClassVar[dict[str, Any]] = {
        "il": "İstanbul",
        "ilce": "Kadıköy",
        "istasyonId": 17062,
        "enlem": 40.98,
        "boylam": 29.03,
        "guncel": {
            "sicaklik": 27.4,
            "durum": "Parçalı Bulutlu",
            "ruzgarHizi": 12,
            "nem": 55,
            "kaynak": "mgm",
        },
        "tahmin": [
            {"tarih": "2026-09-16", "enDusuk": 20, "enYuksek": 27, "durum": "Parçalı Bulutlu", "ruzgarHizi": 12},
            {"tarih": "2026-09-17", "enDusuk": 19, "enYuksek": 24, "durum": "Hafif Yağmurlu", "ruzgarHizi": 18},
            {"tarih": "2026-09-18", "enDusuk": 17, "enYuksek": 22, "durum": "Yağmurlu", "ruzgarHizi": 22},
            {"tarih": "2026-09-19", "enDusuk": 15, "enYuksek": 20, "durum": "Çok Bulutlu", "ruzgarHizi": 45},
            {"tarih": "2026-09-20", "enDusuk": 14, "enYuksek": 33, "durum": "Açık", "ruzgarHizi": 8},
        ],
        "gunDogumu": "06:45",
        "gunBatimi": "19:20",
        "ayEvresi": {"evreAdi": "Dolunay"},
    }

    def test_ozet_paragrafi_guncel_durumu_icerir(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        with patch.object(MGMWeather, "hava_durumu", return_value=self._HAVA_DURUMU_ORNEK):
            sonuc = client.akilli_ozet("İstanbul", "Kadıköy")

        self.assertIn("27.4°C", sonuc["ozet"])
        self.assertIn("parçalı bulutlu", sonuc["ozet"].lower())
        self.assertEqual(sonuc["il"], "İstanbul")
        self.assertEqual(sonuc["ilce"], "Kadıköy")

    def test_yagisli_gunler_anahtar_noktalara_eklenir(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        with patch.object(MGMWeather, "hava_durumu", return_value=self._HAVA_DURUMU_ORNEK):
            sonuc = client.akilli_ozet("İstanbul")

        yagisli_noktalar = [n for n in sonuc["anahtarNoktalar"] if "yağış bekleniyor" in n]
        self.assertEqual(len(yagisli_noktalar), 2)  # Hafif Yağmurlu + Yağmurlu

    def test_esik_asan_ruzgar_ve_sicaklik_uyarilara_eklenir(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        with patch.object(MGMWeather, "hava_durumu", return_value=self._HAVA_DURUMU_ORNEK):
            sonuc = client.akilli_ozet("İstanbul")

        self.assertTrue(any("kuvvetli rüzgar" in u.lower() for u in sonuc["uyarilar"]))
        self.assertTrue(any("33°c" in u.lower() for u in sonuc["uyarilar"]))

    def test_sicaklik_trend_yukselis_dogru_hesaplanir(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        with patch.object(MGMWeather, "hava_durumu", return_value=self._HAVA_DURUMU_ORNEK):
            sonuc = client.akilli_ozet("İstanbul")

        # ilk gün enYuksek=27, son gün enYuksek=33 -> +6.0
        self.assertEqual(sonuc["trend"], {"yon": "yukseliyor", "farkC": 6.0})

    def test_gun_etiketleri_bugun_yarin_ve_hafta_gunu_adi_kullanir(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        with (
            patch.object(MGMWeather, "hava_durumu", return_value=self._HAVA_DURUMU_ORNEK),
            _SahteSaat("2026-09-16T12:00:00"),
        ):
            sonuc = client.akilli_ozet("İstanbul")

        self.assertIn("Bugün", sonuc["ozet"])
        self.assertIn("Yarın", sonuc["ozet"])
        # 2026-09-18 Cuma, 2026-09-19 Cumartesi, 2026-09-20 Pazar
        self.assertIn("Cuma", sonuc["ozet"])
        self.assertIn("Cumartesi", sonuc["ozet"])
        self.assertIn("Pazar", sonuc["ozet"])

    def test_liste_yarindan_basliyorsa_ilk_gun_bugun_diye_etiketlenmez(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        with (
            patch.object(MGMWeather, "hava_durumu", return_value=self._HAVA_DURUMU_ORNEK),
            _SahteSaat("2026-09-15T21:00:00"),
        ):
            ozet = client.akilli_ozet("İstanbul")["ozet"]

        self.assertNotIn("Bugün", ozet)
        self.assertIn("Yarın 20/27°C", ozet)

    def test_bos_tahmin_ve_guncelde_ozet_bos_dusmez(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        bos_veri = {"il": "Rize", "ilce": None, "guncel": {}, "tahmin": []}
        with patch.object(MGMWeather, "hava_durumu", return_value=bos_veri):
            sonuc = client.akilli_ozet("Rize")

        self.assertTrue(sonuc["ozet"])
        self.assertIn("yeterli veri yok", sonuc["ozet"])
        self.assertEqual(sonuc["anahtarNoktalar"], [])
        self.assertEqual(sonuc["trend"], {"yon": "bilinmiyor", "farkC": None})


class _HtmlDummyResponse:
    """Piri Reis sayfası gibi JSON değil HTML dönen uç noktalar için
    sahte yanıt (resp.text kullanılır, resp.json() değil)."""

    def __init__(self, text: str):
        self.status_code = 200
        self.text = text

    def raise_for_status(self):
        return None


def _piri_reis_html(istasyonlar_verisi: Any) -> str:
    yuk = {"props": {"pageProps": {"data": istasyonlar_verisi}}}
    return (
        '<html><body><script id="__NEXT_DATA__" type="application/json">'
        + json.dumps(yuk)
        + "</script></body></html>"
    )


class _KaliteDenizUrlSession:
    """`_UrlBazliSession`in HTML (Piri Reis) yanıtlarını da destekleyen
    hali: davranış bir `str` ise `_HtmlDummyResponse`, değilse (dict/
    list) `_DummyResponse` (JSON) olarak sarılır."""

    def __init__(self, davranislar: dict[str, Any]):
        self.davranislar = davranislar
        self.calls: list[str] = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        for parca, davranis in self.davranislar.items():
            if parca in url:
                if isinstance(davranis, Exception):
                    raise davranis
                if isinstance(davranis, str):
                    return _HtmlDummyResponse(davranis)
                return _DummyResponse(davranis)
        raise AssertionError(f"Beklenmeyen URL çağrıldı: {url}")


def _open_meteo_hk_yuku(pm10=30.0, pm25=15.0, no2=8.0, uv=4.5, avrupa_hki=25):
    return {
        "current": {
            "pm10": pm10,
            "pm2_5": pm25,
            "nitrogen_dioxide": no2,
            "uv_index": uv,
            "european_aqi": avrupa_hki,
            "time": "2026-09-20T10:00",
        }
    }


def _ibb_istasyon_listesi_yuku():
    return [
        {"Id": "TR001", "Name": "Kadıköy İstasyonu", "Adress": "Kadıköy", "Location": "40.98, 29.03"},
        {"Id": "TR002", "Name": "Uzak İstasyon", "Location": "39.0, 27.0"},
        {"Id": "TR003", "Name": "Bozuk Konum", "Location": "tek-parca"},
        {"Id": "TR004", "Name": "Geçersiz Sayı", "Location": "abc, def"},
    ]


def _ibb_olcum_yuku(pm10=45.2, no2=12.1):
    return [
        {
            "ReadTime": "2026-09-20 09:00:00",
            "Concentration": {"PM10": pm10, "NO2": no2, "SO2": 5.0, "O3": 30.0, "CO": 0.5},
            "AQI": {"AQI": 55},
        },
        {
            "ReadTime": "2026-09-20 10:00:00",  # en güncel -> bu seçilmeli
            "Concentration": {"PM10": pm10 + 1, "NO2": no2 + 1},
            "AQI": {},
        },
    ]


class TestHavaKalitesi(unittest.TestCase):
    """hava_kalitesi(): İBB (öncelik, yalnızca İstanbul) + Open-Meteo
    (PM2.5/UV/fallback) kaynak birleştirme mantığı."""

    def test_ibb_kapsami_disindaki_konumda_tamamen_open_meteo_kullanilir(self):
        session = _KaliteDenizUrlSession(
            {
                "GetAQIStations": _ibb_istasyon_listesi_yuku(),
                "air-quality-api.open-meteo.com": _open_meteo_hk_yuku(),
            }
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        # İBB istasyonlarının hepsinden çok uzak bir koordinat (Van civarı)
        sonuc = client.hava_kalitesi(38.5, 43.4)

        self.assertEqual(sonuc["kaynaklar"]["pm10"], "open-meteo")
        self.assertEqual(sonuc["kaynaklar"]["no2"], "open-meteo")
        self.assertIsNone(sonuc["istasyon"])
        self.assertEqual(sonuc["pm10"], 30.0)

    def test_ibb_istasyonu_bulununca_pm10_ve_no2_ibbden_gelir(self):
        session = _KaliteDenizUrlSession(
            {
                "GetAQIStations": _ibb_istasyon_listesi_yuku(),
                "GetAQIByStationId": _ibb_olcum_yuku(pm10=45.2, no2=12.1),
                "air-quality-api.open-meteo.com": _open_meteo_hk_yuku(),
            }
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.hava_kalitesi(40.98, 29.03)  # Kadıköy istasyonuna yakın

        self.assertEqual(sonuc["kaynaklar"]["pm10"], "ibb")
        self.assertEqual(sonuc["kaynaklar"]["no2"], "ibb")
        self.assertEqual(sonuc["pm10"], 46.2)  # en güncel kayıttan (10:00)
        # PM2.5/UV her zaman Open-Meteo'dan tamamlanır
        self.assertEqual(sonuc["pm25"], 15.0)
        self.assertEqual(sonuc["kaynaklar"]["pm25"], "open-meteo")
        self.assertEqual(sonuc["istasyon"]["ad"], "Kadıköy İstasyonu")

    def test_ibb_olcumu_ttl_boyunca_cachelenir_ve_istanbul_saatiyle_sorulur(self):
        client = MGMWeather(timeout=1, retry_total=0)
        client.session = MagicMock()
        client.session.get.return_value = _DummyResponse(_ibb_olcum_yuku())
        with _SahteSaat("2026-12-28T12:00:00") as saat:
            client._ibb_olcum("TR001")
            params = client.session.get.call_args.kwargs["params"]
            self.assertEqual(params["StartDate"], "28.12.2026 09:00:00")
            self.assertEqual(params["EndDate"], "28.12.2026 12:00:00")

            saat.ayarla("2026-12-28T12:09:00")
            client._ibb_olcum("TR001")
            self.assertEqual(client.session.get.call_count, 1)
            client._ibb_olcum("TR002")  # başka istasyon ayrı kayıt
            self.assertEqual(client.session.get.call_count, 2)

            saat.ayarla("2026-12-28T12:20:00")  # TTL + SWR doldu
            client._ibb_olcum("TR001")
            self.assertEqual(client.session.get.call_count, 3)

    def test_ibb_olcumu_basarisiz_olunca_open_meteoya_dusulur(self):
        session = _KaliteDenizUrlSession(
            {
                "GetAQIStations": _ibb_istasyon_listesi_yuku(),
                "GetAQIByStationId": requests.ConnectionError("ibb çöktü"),
                "air-quality-api.open-meteo.com": _open_meteo_hk_yuku(),
            }
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.hava_kalitesi(40.98, 29.03)

        self.assertEqual(sonuc["kaynaklar"]["pm10"], "open-meteo")
        self.assertIsNone(sonuc["istasyon"])

    def test_open_meteo_basarisiz_olunca_hata_firlatilir(self):
        session = _KaliteDenizUrlSession(
            {"air-quality-api.open-meteo.com": requests.ConnectionError("open-meteo çöktü")}
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client.hava_kalitesi(40.98, 29.03)


class TestPolenIndeksi(unittest.TestCase):
    """polen_indeksi(): CAMS Avrupa modelinden tür bazlı seviye
    sınıflandırması ve baskın tür/genel risk hesaplaması."""

    def test_normal_yanitta_seviyeler_ve_baskin_tur_dogru_hesaplanir(self):
        yuk = {
            "current": {
                "grass_pollen": 10,     # dusuk(20) altında -> Düşük
                "birch_pollen": 200,    # orta(90) üstü, yuksek(500) altı -> Yüksek
                "alder_pollen": 0,      # -> Yok
                "mugwort_pollen": None, # -> Veri Yok
                "olive_pollen": 5,
                "ragweed_pollen": 5,
                "time": "2026-09-20T10:00",
            }
        }
        session = _KaliteDenizUrlSession({"air-quality-api.open-meteo.com": yuk})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.polen_indeksi(41.0, 29.0)

        self.assertEqual(sonuc["turler"]["grass_pollen"]["seviye"], "Düşük")
        self.assertEqual(sonuc["turler"]["birch_pollen"]["seviye"], "Yüksek")
        self.assertEqual(sonuc["turler"]["alder_pollen"]["seviye"], "Yok")
        self.assertEqual(sonuc["turler"]["mugwort_pollen"]["seviye"], "Veri Yok")
        self.assertEqual(sonuc["baskinTur"], "huş")  # en yüksek seviyeli tür
        self.assertEqual(sonuc["genelRiskSeviyesi"], "Yüksek")

    def test_tum_turler_veri_yoksa_genel_risk_veri_yok_doner(self):
        turler = (
            "grass_pollen", "birch_pollen", "alder_pollen",
            "mugwort_pollen", "olive_pollen", "ragweed_pollen",
        )
        yuk = {"current": dict.fromkeys(turler) | {"time": "2026-09-20T10:00"}}
        session = _KaliteDenizUrlSession({"air-quality-api.open-meteo.com": yuk})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.polen_indeksi(41.0, 29.0)

        self.assertIsNone(sonuc["baskinTur"])
        self.assertEqual(sonuc["genelRiskSeviyesi"], "Veri Yok")

    def test_open_meteo_basarisiz_olunca_hata_firlatilir(self):
        session = _KaliteDenizUrlSession(
            {"air-quality-api.open-meteo.com": requests.ConnectionError("çöktü")}
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client.polen_indeksi(41.0, 29.0)


class TestDenizDurumu(unittest.TestCase):
    """deniz_durumu(): Piri Reis (öncelikli, gerçek istasyon) + Open-Meteo
    (dalga + fallback deniz suyu sıcaklığı) kaynak birleştirme mantığı."""

    _OPEN_METEO_DENIZ_YUKU: ClassVar[dict[str, Any]] = {
        "current": {
            "wave_height": 0.8,
            "wave_period": 4.2,
            "wave_direction": 220,
            "sea_surface_temperature": 22.1,
            "time": "2026-09-20T10:00",
        }
    }

    def test_piri_reis_istasyonu_bulununca_deniz_sicakligi_piri_reisden_gelir(self):
        piri_reis_verisi = [
            {
                "istNo": "1", "istAd": "Kadıköy Açıkları", "il": "İstanbul", "ilce": "Kadıköy",
                "enlem": "40.98", "boylam": "29.03", "denizSicaklik": 23.5,
                "denizVeriZamani": "2026-09-20T09:30",
            }
        ]
        session = _KaliteDenizUrlSession(
            {
                "pirireis.mgm.gov.tr": _piri_reis_html(piri_reis_verisi),
                "marine-api.open-meteo.com": self._OPEN_METEO_DENIZ_YUKU,
            }
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.deniz_durumu(40.98, 29.03)

        self.assertEqual(sonuc["denizSuyuSicakligi"], 23.5)
        self.assertEqual(sonuc["kaynaklar"]["denizSuyuSicakligi"], "piri-reis")
        self.assertEqual(sonuc["kaynaklar"]["dalga"], "open-meteo")
        self.assertEqual(sonuc["dalgaYuksekligi"], 0.8)
        self.assertFalse(sonuc["kapsamDisi"])
        self.assertEqual(sonuc["istasyon"]["il"], "İstanbul")

    def test_piri_reis_sayfa_yapisi_degisince_open_meteoya_dusulur(self):
        session = _KaliteDenizUrlSession(
            {
                "pirireis.mgm.gov.tr": "<html><body>beklenmedik içerik</body></html>",
                "marine-api.open-meteo.com": self._OPEN_METEO_DENIZ_YUKU,
            }
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.deniz_durumu(40.98, 29.03)

        self.assertEqual(sonuc["denizSuyuSicakligi"], 22.1)  # open-meteo değeri
        self.assertEqual(sonuc["kaynaklar"]["denizSuyuSicakligi"], "open-meteo")
        self.assertIsNone(sonuc["istasyon"])

    def test_ikisi_de_kapsam_disiysa_kapsam_disi_true_doner(self):
        bos_yuk = {
            "current": {
                "wave_height": None, "wave_period": None, "wave_direction": None,
                "sea_surface_temperature": None, "time": "2026-09-20T10:00",
            }
        }
        session = _KaliteDenizUrlSession(
            {
                "pirireis.mgm.gov.tr": "<html><body>beklenmedik içerik</body></html>",
                "marine-api.open-meteo.com": bos_yuk,
            }
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.deniz_durumu(38.9, 35.2)  # Kayseri - karasal

        self.assertTrue(sonuc["kapsamDisi"])
        self.assertIsNotNone(sonuc["aciklama"])

    def test_open_meteo_marine_basarisiz_olunca_hata_firlatilir(self):
        session = _KaliteDenizUrlSession(
            {"marine-api.open-meteo.com": requests.ConnectionError("çöktü")}
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client.deniz_durumu(40.98, 29.03)


class TestIbbVePiriReisYardimcilari(unittest.TestCase):
    """İBB istasyon listesi/en-yakın-istasyon ve Piri Reis sayfa ayrıştırma
    yardımcı fonksiyonlarının doğrudan testleri (hata/kenar durumları)."""

    def test_ibb_istasyon_listesi_bozuk_kayitlari_atlar(self):
        session = _KaliteDenizUrlSession({"GetAQIStations": _ibb_istasyon_listesi_yuku()})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        istasyonlar = client._ibb_istasyonlari()

        # 4 kayıttan yalnızca 2'si geçerli (tek parçalı ve abc,def olanlar atlanır)
        self.assertEqual(len(istasyonlar), 2)
        self.assertEqual(istasyonlar[0]["enlem"], 40.98)

    def test_ibb_istasyon_listesi_tamamen_bozuksa_hata_firlatir(self):
        session = _KaliteDenizUrlSession({"GetAQIStations": [{"Location": "tek-parca"}]})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client._ibb_istasyonlari()

    def test_ibb_en_yakin_istasyon_mesafe_disindaysa_none_doner(self):
        session = _KaliteDenizUrlSession({"GetAQIStations": _ibb_istasyon_listesi_yuku()})
        client = MGMWeather(
            cache_ttl_seconds=0, timeout=1, retry_total=0, ibb_max_mesafe_km=1.0
        )
        client.session = session

        # İstasyonlardan çok uzak bir koordinat
        sonuc = client._ibb_en_yakin_istasyon(38.5, 43.4)
        self.assertIsNone(sonuc)

    def test_piri_reis_next_data_bulunamazsa_hata_firlatir(self):
        session = _KaliteDenizUrlSession(
            {"pirireis.mgm.gov.tr": "<html><body>script yok</body></html>"}
        )
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client._piri_reis_deniz_istasyonlari()

    def test_piri_reis_next_data_bozuk_jsonsa_hata_firlatir(self):
        bozuk_html = (
            '<html><body><script id="__NEXT_DATA__" type="application/json">'
            "{bozuk-json"
            "</script></body></html>"
        )
        session = _KaliteDenizUrlSession({"pirireis.mgm.gov.tr": bozuk_html})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client._piri_reis_deniz_istasyonlari()

    def test_piri_reis_denizsicakligi_olmayan_kayitlar_atlanir(self):
        veri = [
            {"istNo": "1", "enlem": "40.0", "boylam": "29.0", "denizSicaklik": None},
            {"istNo": "2", "enlem": "40.1", "boylam": "29.1", "denizSicaklik": 20.0},
        ]
        session = _KaliteDenizUrlSession({"pirireis.mgm.gov.tr": _piri_reis_html(veri)})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        istasyonlar = client._piri_reis_deniz_istasyonlari()
        self.assertEqual(len(istasyonlar), 1)
        self.assertEqual(istasyonlar[0]["istasyonId"], "2")


class TestHaritaGeojson(unittest.TestCase):
    """il_sinirlari_geojson() + harita_geojson(): GeoJSON sınır verisi +
    81 il için paralel sıcaklık birleştirme, hatada null değerlere
    düşme, çözülemeyen il adlarında da feature'ın korunması."""

    def test_il_sinirlari_geojson_basarili(self):
        yuk = {
            "type": "FeatureCollection",
            "features": [{"properties": {"name": "İstanbul"}, "geometry": {}}],
        }
        session = _CountingSession(yuk)
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        self.assertEqual(client.il_sinirlari_geojson(), yuk)

    def test_il_sinirlari_geojson_beklenmeyen_formatta_hata_firlatir(self):
        session = _CountingSession({"type": "Yanlış", "features": []})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client.il_sinirlari_geojson()

    def test_il_sinirlari_geojson_bos_features_hata_firlatir(self):
        session = _CountingSession({"type": "FeatureCollection", "features": []})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client.il_sinirlari_geojson()

    def test_il_sinirlari_geojson_istek_hatasinda_hata_firlatir(self):
        session = _AyarlanabilirSession(basarisiz_sayisi=99, payload={})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client.il_sinirlari_geojson()

    def test_harita_geojson_basarili_ve_hatali_illeri_birlestirir(self):
        sinirlar = {
            "type": "FeatureCollection",
            "features": [
                {"properties": {"name": "İstanbul"}, "geometry": {"type": "Point"}},
                {"properties": {"name": "Ankara"}, "geometry": {"type": "Point"}},
                {"properties": {"name": "Bilinmeyen Hayali İl"}, "geometry": {}},
            ],
        }

        def sahte_ilce_istasyonu(il_adi, ilce=None):
            if il_adi == "İstanbul":
                raise MGMWeatherError("istasyon bulunamadı (test)")
            return {"istasyonId": 1, "enlem": 40.0, "boylam": 30.0}

        def sahte_guncel_durum(istasyon_id, enlem=None, boylam=None):
            return {"sicaklik": 22.5, "durum": "Açık", "olcumZamani": "2026-09-20T10:00"}

        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        with (
            patch.object(MGMWeather, "il_sinirlari_geojson", return_value=sinirlar),
            patch.object(MGMWeather, "ilce_istasyonu", side_effect=sahte_ilce_istasyonu),
            patch.object(MGMWeather, "guncel_durum_yedekli", side_effect=sahte_guncel_durum),
        ):
            sonuc = client.harita_geojson()

        self.assertEqual(sonuc["type"], "FeatureCollection")
        by_name = {f["properties"]["name"]: f["properties"] for f in sonuc["features"]}

        # İstanbul: ilce_istasyonu hata verdi -> null değerlerle korunur
        self.assertIsNone(by_name["İstanbul"]["sicaklik"])

        # Ankara: başarılı -> sicaklik/durum dolu
        self.assertEqual(by_name["Ankara"]["sicaklik"], 22.5)
        self.assertEqual(by_name["Ankara"]["durum"], "Açık")

        # Çözülemeyen il adı: yine de feature listede kalır, il=ham ad, sicaklik null
        self.assertIn("Bilinmeyen Hayali İl", by_name)
        self.assertIsNone(by_name["Bilinmeyen Hayali İl"]["sicaklik"])

    def test_geojson_il_adini_coz_alias_sozlugunden_bulur(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        # GEOJSON_IL_ALIASLARI en az bir gerçek alias içermeli; boşsa da
        # fuzzy-match üzerinden aynı isim çözülür (aşağıdaki genel test).
        sonuc = client._geojson_il_adini_coz("İstanbul")
        self.assertEqual(sonuc, "İstanbul")

    def test_geojson_il_adini_coz_taninmayan_isimde_none_donebilir(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        sonuc = client._geojson_il_adini_coz("Tamamen Alakasız Rastgele Metin 12345")
        self.assertIsNone(sonuc)


class TestDonKiragiRiski(unittest.TestCase):
    """don_kiragi_riski(): günlük en düşük sıcaklığa göre risk
    sınıflandırması, kırağı oluşum koşulu tespiti, genel risk seviyesi."""

    def _client(self):
        return MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)

    def test_esik_sinirlarina_gore_seviyeler_dogru_atanir(self):
        gunler = [
            {"tarih": "g1", "enDusuk": -15, "enYuksekNem": 30, "ruzgarHizi": 20},  # Çok Kuvvetli
            {"tarih": "g2", "enDusuk": -7, "enYuksekNem": 30, "ruzgarHizi": 20},   # Kuvvetli
            {"tarih": "g3", "enDusuk": -3, "enYuksekNem": 30, "ruzgarHizi": 20},   # Orta
            {"tarih": "g4", "enDusuk": -1, "enYuksekNem": 30, "ruzgarHizi": 20},   # Hafif
            {"tarih": "g5", "enDusuk": 2, "enYuksekNem": 30, "ruzgarHizi": 20},    # Kırağı Riski
            {"tarih": "g6", "enDusuk": 10, "enYuksekNem": 30, "ruzgarHizi": 20},   # Risk Yok
        ]
        client = self._client()
        with patch.object(MGMWeather, "gunluk_tahmin", return_value=gunler):
            sonuc = client.don_kiragi_riski(12345, il="Erzurum")

        beklenen = [
            "Çok Kuvvetli Don", "Kuvvetli Don", "Orta Don",
            "Hafif Don", "Kırağı Riski", "Risk Yok",
        ]
        self.assertEqual([g["seviye"] for g in sonuc["gunler"]], beklenen)
        self.assertEqual(sonuc["genelRiskSeviyesi"], "Çok Kuvvetli Don")  # en yüksek risk
        self.assertEqual(sonuc["il"], "Erzurum")

    def test_endusuk_yoksa_bilinmiyor_seviyesi_atanir(self):
        gunler = [{"tarih": "g1", "enDusuk": None, "enYuksekNem": None, "ruzgarHizi": None}]
        client = self._client()
        with patch.object(MGMWeather, "gunluk_tahmin", return_value=gunler):
            sonuc = client.don_kiragi_riski(12345)

        self.assertEqual(sonuc["gunler"][0]["seviye"], "Bilinmiyor")
        self.assertFalse(sonuc["gunler"][0]["kiragiKosuluUygun"])

    def test_dusuk_ruzgar_yuksek_nem_kiragi_kosulu_uygun_isaretlenir(self):
        gunler = [{"tarih": "g1", "enDusuk": 2.0, "enYuksekNem": 75, "ruzgarHizi": 5}]
        client = self._client()
        with patch.object(MGMWeather, "gunluk_tahmin", return_value=gunler):
            sonuc = client.don_kiragi_riski(12345)

        self.assertTrue(sonuc["gunler"][0]["kiragiKosuluUygun"])

    def test_yuksek_ruzgar_kiragi_kosulunu_gecersiz_kilar(self):
        gunler = [{"tarih": "g1", "enDusuk": 2.0, "enYuksekNem": 75, "ruzgarHizi": 25}]
        client = self._client()
        with patch.object(MGMWeather, "gunluk_tahmin", return_value=gunler):
            sonuc = client.don_kiragi_riski(12345)

        self.assertFalse(sonuc["gunler"][0]["kiragiKosuluUygun"])

    def test_bos_gun_listesi_risk_yok_doner(self):
        client = self._client()
        with patch.object(MGMWeather, "gunluk_tahmin", return_value=[]):
            sonuc = client.don_kiragi_riski(12345)

        self.assertEqual(sonuc["gunler"], [])
        self.assertEqual(sonuc["genelRiskSeviyesi"], "Risk Yok")


class TestGunDogumuBatimi(unittest.TestCase):
    def test_basarili_yanit_saat_dakika_formatinda_doner(self):
        yuk = {
            "results": {
                "sunrise": "2026-09-20T03:30:00+00:00",
                "sunset": "2026-09-20T16:45:00+00:00",
            }
        }
        session = _CountingSession(yuk)
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        sonuc = client.gun_dogumu_batimi(41.0, 29.0)

        self.assertEqual(sonuc["gunDogumu"], "06:30")  # UTC+3
        self.assertEqual(sonuc["gunBatimi"], "19:45")

    def test_istek_hatasinda_hata_firlatir(self):
        session = _AyarlanabilirSession(basarisiz_sayisi=99, payload={})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client.gun_dogumu_batimi(41.0, 29.0)

    def test_beklenmeyen_json_yapisinda_hata_firlatir(self):
        session = _CountingSession({"beklenmeyen": "yapı"})
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        client.session = session

        with self.assertRaises(MGMWeatherError):
            client.gun_dogumu_batimi(41.0, 29.0)


class TestAyEvresi(unittest.TestCase):
    def test_bilinen_dolunay_tarihinde_dolunay_hesaplanir(self):
        # 2026-08-28 civarı bilinen bir dolunay tarihi (astronomik referans)
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        sonuc = client.ay_evresi(_dt.date(2026, 8, 28))

        self.assertEqual(sonuc["evreAdi"], "Dolunay")
        self.assertGreater(sonuc["aydinlanmaOrani"], 0.9)

    def test_tarih_verilmezse_bugunun_evresi_hesaplanir(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        sonuc = client.ay_evresi()

        self.assertIn(sonuc["evreAdi"], client._AY_EVRE_ADLARI)
        self.assertGreaterEqual(sonuc["yasGunu"], 0)
        self.assertLess(sonuc["yasGunu"], 30)

    def test_donus_degerleri_beklenen_araliktadir(self):
        client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)
        sonuc = client.ay_evresi(_dt.date(2026, 1, 1))

        self.assertGreaterEqual(sonuc["aydinlanmaOrani"], 0.0)
        self.assertLessEqual(sonuc["aydinlanmaOrani"], 1.0)
        self.assertIsInstance(sonuc["buyuyorMu"], bool)


class TestHaversineVeYardimciHesaplamalar(unittest.TestCase):
    """_haversine_km, _polen_seviyesi, _sozlukten_kirletici_deger gibi
    saf yardımcı fonksiyonların doğrudan birim testleri."""

    def setUp(self):
        self.client = MGMWeather(cache_ttl_seconds=0, timeout=1, retry_total=0)

    def test_haversine_ayni_nokta_sifir_doner(self):
        self.assertAlmostEqual(self.client._haversine_km(41.0, 29.0, 41.0, 29.0), 0.0, places=6)

    def test_haversine_bilinen_mesafeye_yakin_sonuc_verir(self):
        # İstanbul (Kadıköy) - Ankara (Kızılay) yaklaşık 350-360 km
        mesafe = self.client._haversine_km(40.98, 29.03, 39.92, 32.85)
        self.assertGreater(mesafe, 320)
        self.assertLess(mesafe, 380)

    def test_polen_seviyesi_esik_sinirlari(self):
        self.assertEqual(self.client._polen_seviyesi("grass_pollen", None), "Veri Yok")
        self.assertEqual(self.client._polen_seviyesi("grass_pollen", 0), "Yok")
        self.assertEqual(self.client._polen_seviyesi("grass_pollen", 15), "Düşük")
        self.assertEqual(self.client._polen_seviyesi("grass_pollen", 35), "Orta")
        self.assertEqual(self.client._polen_seviyesi("grass_pollen", 100), "Yüksek")
        self.assertEqual(self.client._polen_seviyesi("grass_pollen", 500), "Çok Yüksek")

    def test_sozlukten_kirletici_deger_buyuk_kucuk_harf_duyarsiz(self):
        veri = {"pm10": "45.2", "NO2": "bozuk-sayi"}
        self.assertEqual(self.client._sozlukten_kirletici_deger(veri, "PM10"), 45.2)
        self.assertIsNone(self.client._sozlukten_kirletici_deger(veri, "NO2"))
        self.assertIsNone(self.client._sozlukten_kirletici_deger(veri, "OLMAYAN"))


if __name__ == "__main__":
    unittest.main()
