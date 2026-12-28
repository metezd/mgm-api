from __future__ import annotations

import datetime as _dt
import math
from typing import Any

from ._errors import MGMWeatherError


class _DonGunAyMixin:
    """Don/kiragi riski, gun dogumu/batimi, ay evresi."""

    def _don_seviyesi(self, en_dusuk: float | None) -> tuple[str, str]:
        if en_dusuk is None:
            return "Bilinmiyor", "Tahmin verisi eksik."
        for esik, seviye, aciklama in self._DON_ESIKLERI:
            if en_dusuk <= esik:
                return seviye, aciklama
        return "Risk Yok", "Don/kırağı beklenmiyor."

    def don_kiragi_riski(self, istasyon_id: int | str, il: str = "", ilce: str | None = None) -> dict[str, Any]:
        """
        Verilen istasyon için 5 günlük tarımsal don/kırağı riski tahmini.

        Yöntem: gunluk_tahmin()'den gelen günlük en düşük sıcaklık (°C)
        eşik tablosuna göre sınıflandırılır (Kırağı Riski / Hafif /
        Orta / Kuvvetli / Çok Kuvvetli Don). Ayrıca düşük rüzgar
        (<10 km/h) + yüksek nem (>%60) birlikte görüldüğünde radyatif
        kırağı oluşumu için elverişli koşul olduğu ayrıca işaretlenir
        (`kiragiKosuluUygun`). Bu, çıplak gökyüzü/durgun gece gibi
        klasik kırağı oluşum koşullarının sıcaklık dışı bir yaklaşımıdır.

        Not: Bu, MGM'nin resmi bir don uyarı ürünü DEĞİLDİR. 5 günlük
        sıcaklık tahmininden türetilmiş bir risk göstergesidir. Kritik
        tarımsal kararlar için MGM'nin resmi tarım meteorolojisi
        bültenleri esas alınmalıdır.
        """
        gunler = self.gunluk_tahmin(istasyon_id)

        sonuc_gunler = []
        seviye_sirasi = {
            "Risk Yok": 0,
            "Bilinmiyor": 0,
            "Kırağı Riski": 1,
            "Hafif Don": 2,
            "Orta Don": 3,
            "Kuvvetli Don": 4,
            "Çok Kuvvetli Don": 5,
        }
        en_yuksek_risk_sirasi = 0
        for gun in gunler:
            en_dusuk = gun.get("enDusuk")
            nem = gun.get("enYuksekNem")
            ruzgar = gun.get("ruzgarHizi")
            seviye, aciklama = self._don_seviyesi(
                float(en_dusuk) if en_dusuk is not None else None
            )
            kiragi_kosulu_uygun = (
                en_dusuk is not None
                and float(en_dusuk) <= 4.0
                and nem is not None
                and float(nem) >= 60.0
                and ruzgar is not None
                and float(ruzgar) < 10.0
            )
            sonuc_gunler.append(
                {
                    "tarih": gun.get("tarih"),
                    "enDusukSicaklik": en_dusuk,
                    "seviye": seviye,
                    "aciklama": aciklama,
                    "kiragiKosuluUygun": kiragi_kosulu_uygun,
                }
            )
            en_yuksek_risk_sirasi = max(
                en_yuksek_risk_sirasi, seviye_sirasi.get(seviye, 0)
            )

        genel_seviye = next(
            (k for k, v in seviye_sirasi.items() if v == en_yuksek_risk_sirasi),
            "Risk Yok",
        )
        return {
            "il": il,
            "ilce": ilce,
            "genelRiskSeviyesi": genel_seviye,
            "gunler": sonuc_gunler,
            "aciklama": (
                "5 günlük sıcaklık tahmininden türetilmiş sezgisel risk "
                "göstergesidir, MGM'nin resmi don uyarı ürünü değildir."
            ),
        }

    # Saatlik tahmin


    def gun_dogumu_batimi(
        self, enlem: float, boylam: float, tarih: _dt.date | None = None
    ) -> dict[str, str]:
        """
        Gün doğumu ve batımı, İstanbul saatiyle "HH:MM". Dış servis
        kullanmaz: NOAA güneş hesabı denklemleriyle yerelde hesaplanır
        (https://gml.noaa.gov/grad/solcalc/). Güneşin üst kenarı ve ortalama
        kırılma için 90.833° başucu açısı alınır.
        """
        tarih = tarih or self._yerel_simdi().date()
        tz = _dt.timezone(_dt.timedelta(hours=3))
        gece_yarisi = _dt.datetime.combine(tarih, _dt.time(), tzinfo=_dt.UTC)

        def an(yon: int) -> _dt.datetime:
            dakika = 720 - 4 * boylam
            for _ in range(3):  # denklem o andaki güneş konumuna bağlı, birkaç adımda oturur
                zaman_denklemi, deklinasyon = self._gunes_konumu(gece_yarisi, dakika)
                fi = math.radians(enlem)
                kosinus = math.cos(math.radians(90.833)) / (
                    math.cos(fi) * math.cos(deklinasyon)
                ) - math.tan(fi) * math.tan(deklinasyon)
                if not -1 <= kosinus <= 1:
                    raise MGMWeatherError("Bu konumda bugün güneş doğmuyor ya da batmıyor.")
                saat_acisi = math.degrees(math.acos(kosinus))
                dakika = 720 - 4 * (boylam + yon * saat_acisi) - zaman_denklemi
            return gece_yarisi + _dt.timedelta(minutes=round(dakika))

        return {
            "gunDogumu": an(1).astimezone(tz).strftime("%H:%M"),
            "gunBatimi": an(-1).astimezone(tz).strftime("%H:%M"),
        }

    @staticmethod
    def _gunes_konumu(gece_yarisi: _dt.datetime, dakika: float) -> tuple[float, float]:
        """(zaman denklemi [dakika], güneşin deklinasyonu [radyan])."""
        j2000 = _dt.datetime(2000, 1, 1, 12, tzinfo=_dt.UTC)
        t = ((gece_yarisi - j2000).total_seconds() / 86400 + dakika / 1440) / 36525
        l0 = math.radians((280.46646 + t * (36000.76983 + t * 0.0003032)) % 360)
        m = math.radians(357.52911 + t * (35999.05029 - 0.0001537 * t))
        e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
        merkez = (
            math.sin(m) * (1.914602 - t * (0.004817 + 0.000014 * t))
            + math.sin(2 * m) * (0.019993 - 0.000101 * t)
            + math.sin(3 * m) * 0.000289
        )
        omega = math.radians(125.04 - 1934.136 * t)
        gorunen_boylam = math.radians(math.degrees(l0) + merkez - 0.00569 - 0.00478 * math.sin(omega))
        egiklik = 23 + (26 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60) / 60
        egiklik = math.radians(egiklik + 0.00256 * math.cos(omega))
        deklinasyon = math.asin(math.sin(egiklik) * math.sin(gorunen_boylam))
        y = math.tan(egiklik / 2) ** 2
        zaman_denklemi = 4 * math.degrees(
            y * math.sin(2 * l0)
            - 2 * e * math.sin(m)
            + 4 * e * y * math.sin(m) * math.cos(2 * l0)
            - 0.5 * y * y * math.sin(4 * l0)
            - 1.25 * e * e * math.sin(2 * m)
        )
        return zaman_denklemi, deklinasyon

    _AY_EVRE_ADLARI = (
        "Yeni Ay",
        "Hilal (Büyüyen)",
        "İlk Dördün",
        "Şişkin Ay (Büyüyen)",
        "Dolunay",
        "Şişkin Ay (Küçülen)",
        "Son Dördün",
        "Hilal (Küçülen)",
    )
    _SINODIK_AY_GUN = 29.530588861
    # 2000-01-06 18:14 UTC referans yeni ay (bilinen astronomik epoch)
    _AY_EPOKU = _dt.datetime(2000, 1, 6, 18, 14, tzinfo=_dt.UTC)

    def ay_evresi(self, tarih: _dt.date | None = None) -> dict[str, Any]:
        """
        Verilen tarih (UTC gün ortası referans alınarak) için ay evresini
        yerel olarak hesaplar, dış servis/bağımlılık gerektirmez.

        Döner: evreAdi, yasGunu (0-29.53), aydinlanmaOrani (0-1),
        buyuyorMu (bir sonraki dolunaya mı yaklaşıyor).
        """
        an = _dt.datetime.combine(
            tarih or _dt.datetime.now(_dt.UTC).date(),
            _dt.time(hour=12),
            tzinfo=_dt.UTC,
        )
        gecen_gun = (an - self._AY_EPOKU).total_seconds() / 86400.0
        yas = gecen_gun % self._SINODIK_AY_GUN

        evre_orani = yas / self._SINODIK_AY_GUN  # 0-1
        evre_indeksi = int((evre_orani * 8) + 0.5) % 8
        aydinlanma = (1 - math.cos(2 * math.pi * evre_orani)) / 2

        return {
            "evreAdi": self._AY_EVRE_ADLARI[evre_indeksi],
            "yasGunu": round(yas, 2),
            "aydinlanmaOrani": round(aydinlanma, 4),
            "buyuyorMu": evre_orani < 0.5,
        }

