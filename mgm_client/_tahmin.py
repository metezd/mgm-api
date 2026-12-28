from __future__ import annotations

from typing import Any

from ._constants import CONDITION_CODES, _tr_normalize
from ._errors import MGMWeatherError


class _TahminMixin:
    """Gunluk ve saatlik tahmin."""

    def _tahmin_ttl(self) -> float:
        if self.cache_ttl_seconds <= 0:
            return self.cache_ttl_seconds
        return self.tahmin_ttl_saniye

    @staticmethod
    def tahmin_istasyon_id(istasyon: dict[str, Any]) -> int | str | None:
        """Günlük tahminin istasyon numarası. MGM bunu anlık durumunkinden
        (merkezId) ayrı verir; bazı ilçelerde ikisi farklıdır ve merkezId ile
        sorulan tahmin boş döner."""
        return (
            istasyon.get("gunlukTahminIstNo")
            or istasyon.get("istasyonId")
            or istasyon.get("merkezId")
        )

    def saatlik_istasyon_id(self, istasyon: dict[str, Any]) -> int | str:
        """Saatlik tahminin istasyon numarası. Çoğu ilçenin kendi saatlik
        istasyonu yoktur; o zaman il merkezininki kullanılır."""
        if istasyon.get("saatlikTahminIstNo"):
            return istasyon["saatlikTahminIstNo"]
        il = _tr_normalize(str(istasyon.get("il") or ""))
        for merkez in self._il_merkezleri():
            if il and _tr_normalize(str(merkez.get("il") or "")) == il and merkez.get("saatlikTahminIstNo"):
                return merkez["saatlikTahminIstNo"]
        raise MGMWeatherError(f"'{istasyon.get('il')}' için saatlik tahmin istasyonu bulunamadı.")

    def gunluk_tahmin(self, istasyon_id: int | str) -> list[dict[str, Any]]:
        """Bir istasyonun günlük tahmini: MGM verdiyse bugün + sonraki 5 gün.

        Yanıt `Gun0..Gun5` alanlarıyla gelir ve her günün tarihi `tarihGunN`
        içindedir. `Gun1` bugün değil yarındır; bugünün tahmini (`Gun0`) her
        zaman bulunmaz. `tarihGunN` sonundaki "Z" yanıltıcıdır, tarih yereldir.
        """
        bugun = self._yerel_simdi().date()
        data = self._get(
            "tahminler/gunluk",
            {"istno": istasyon_id},
            ttl_override=self._tahmin_ttl(),
            anahtar_ek={"gun": bugun.isoformat()},
        )
        if not data:
            raise MGMWeatherError(
                f"{istasyon_id} numaralı istasyon için tahmin verisi bulunamadı."
            )
        kayit = data[0]
        gunler: dict[str, dict[str, Any]] = {}
        for gun in range(6):
            tarih = str(kayit.get(f"tarihGun{gun}") or "")[:10]
            # Yeni tahmin yayınlanana kadar dünün kaydı da listede kalabilir
            if not tarih or tarih < bugun.isoformat() or tarih in gunler:
                continue
            kod = kayit.get(f"hadiseGun{gun}")
            gunler[tarih] = {
                "tarih": tarih,
                "enDusuk": kayit.get(f"enDusukGun{gun}"),
                "enYuksek": kayit.get(f"enYuksekGun{gun}"),
                "enDusukNem": kayit.get(f"enDusukNemGun{gun}"),
                "enYuksekNem": kayit.get(f"enYuksekNemGun{gun}"),
                "ruzgarHizi": kayit.get(f"ruzgarHizGun{gun}"),
                "ruzgarYonu": kayit.get(f"ruzgarYonGun{gun}"),
                "durumKodu": kod,
                "durum": CONDITION_CODES.get(kod, kod),
            }
        if not gunler:
            raise MGMWeatherError(
                f"{istasyon_id} numaralı istasyonun tahmininde geçerli tarih bulunamadı."
            )
        return [gunler[tarih] for tarih in sorted(gunler)]

    # Tarımsal don / kırağı riski. MGM'nin ayrı bir resmi don uç noktası
    # yok, bu yüzden 5 günlük tahminin (enDusuk, nem, rüzgar) üzerinden
    # ziraat meteorolojisinde yaygın kullanılan eşiklerle sezgisel bir
    # risk sınıflandırması yapılır. RESMİ MGM DON UYARISI DEĞİLDİR.
    _DON_ESIKLERI = (
        # (üst_sinir_C, seviye, aciklama)
        (-10.0, "Çok Kuvvetli Don", "Hassas tüm bitkiler için ciddi zarar riski."),
        (-5.0, "Kuvvetli Don", "Çoğu bitki türü için zarar riski yüksek."),
        (-2.0, "Orta Don", "Soğuğa hassas bitkilerde zarar görülebilir."),
        (0.0, "Hafif Don", "Hassas fide ve çiçeklerde zarar olasılığı var."),
        (4.0, "Kırağı Riski", "Açık/durgun gecelerde yüzey kırağısı olasılığı var."),
    )



    def saatlik_tahmin(self, istasyon_id: int | str) -> list[dict[str, Any]]:
        """Bir istasyon için saatlik tahmin. `istasyon_id`,
        saatlik_istasyon_id()'den gelen numara olmalıdır.

        gunluk_tahmin() gibi _tahmin_ttl() kullanır (bkz. orada).
        """
        data = self._get(
            "tahminler/saatlik", {"istno": istasyon_id}, ttl_override=self._tahmin_ttl()
        )
        saatler = (data[0].get("tahmin") if data else None) or []
        sonuc = []
        for kayit in saatler:
            kod = kayit.get("hadise")
            tarih = str(kayit.get("tarih") or "")[:19]
            sonuc.append(
                {
                    # "Z" ile gelse de saat İstanbul saatidir
                    "zaman": f"{tarih}+03:00" if tarih else None,
                    "sicaklik": kayit.get("sicaklik"),
                    "hissedilenSicaklik": kayit.get("hissedilenSicaklik"),
                    "nem": kayit.get("nem"),
                    "ruzgarHizi": kayit.get("ruzgarHizi"),
                    "maksimumRuzgarHizi": kayit.get("maksimumRuzgarHizi"),
                    "ruzgarYonu": kayit.get("ruzgarYonu"),
                    "durumKodu": kod,
                    "durum": CONDITION_CODES.get(kod, kod),
                }
            )
        return sonuc

    # Gün doğumu ve batımı (sunrise-sunset.org üzerinden)
