from __future__ import annotations

from typing import Any

from ._constants import _tr_normalize, logger
from ._errors import MGMWeatherError, MGMYerBulunamadiError
from .iller import TURKIYE_ILLERI

# (MGM anahtarı, yanıttaki ad, sayısal kod) — en ağırdan hafife
UYARI_SEVIYELERI = (("red", "kirmizi", 3), ("orange", "turuncu", 2), ("yellow", "sari", 1))

UYARI_HADISELERI: dict[str, str] = {
    "cold": "Soğuk",
    "hot": "Sıcak",
    "fog": "Sis",
    "agricultural": "Zirai Don",
    "ice": "Buzlanma ve Don",
    "dust": "Toz Taşınımı",
    "snowmelt": "Kar Erimesi",
    "avalanche": "Çığ",
    "snow": "Kar",
    "thunderstorm": "Gökgürültülü Sağanak Yağış",
    "wind": "Rüzgar",
    "rain": "Yağmur",
}
_UYARI_GUNLERI = (("today", "bugun"), ("tomorrow", "yarin"))


class _UyariMixin:
    """MGM MeteoUyarı: ilçe bazlı sarı/turuncu/kırmızı uyarılar."""

    def _ilce_katalogu(self) -> list[dict[str, Any]]:
        """Türkiye'nin tüm ilçeleri (MeteoUyarı kataloğu): merkezId, ilPlaka,
        il, ilce, enlem, boylam. Bazı ilçelerin koordinatı 0 gelir."""
        return self._get("meteoalarm/towns", ttl_override=self._ilce_katalogu_ttl()) or []

    def _ilce_katalogu_ttl(self) -> float:
        return self.cache_ttl_seconds if self.cache_ttl_seconds <= 0 else self.ilce_katalogu_ttl_saniye

    def ilceler(self, il: str) -> list[dict[str, Any]]:
        """Bir ilin MGM'deki tüm ilçeleri, ada göre sıralı. MGM'nin koordinat
        vermediği ilçelerde `enlem`/`boylam` None olur."""
        plaka = self._il_kaydi(il)["plakaKodu"]
        return sorted(
            (
                {
                    "merkezId": k.get("merkezId"),
                    "ilce": k.get("ilce"),
                    "enlem": k.get("enlem") or None,
                    "boylam": k.get("boylam") or None,
                }
                for k in self._ilce_katalogu()
                if k.get("ilPlaka") == plaka
            ),
            key=lambda k: _tr_normalize(str(k["ilce"])),
        )

    def _il_kaydi(self, il: str) -> dict[str, Any]:
        """İl adını (typo toleranslı) plaka kodu ve resmi adına çözer."""
        ad = self._il_yakin_eslesme(il)
        kayit = next((k for k in TURKIYE_ILLERI if k["il"] == ad), None)
        if kayit is None:
            raise MGMYerBulunamadiError(f"'{il}' adında bir il bulunamadı.")
        return kayit

    @staticmethod
    def _merkez_id_plakasi(merkez_id: int) -> int:
        """İlçe kodları 9PPSS biçimindedir: PP plaka, SS ilçe sırası."""
        return (merkez_id - 90000) // 100

    @staticmethod
    def _ilce_adi_eslesir(kayit: dict[str, Any], ilce: str) -> bool:
        """'Merkez' ve il adı, 'Rize Merkez' gibi merkez ilçeyle eşleşir."""
        hedef = _tr_normalize(ilce)
        ad = _tr_normalize(str(kayit.get("ilce") or ""))
        il = _tr_normalize(str(kayit.get("il") or ""))
        return hedef == ad or (ad in {"merkez", f"{il} merkez"} and hedef in {"merkez", il})

    def uyarilar(self, il: str | None = None, ilce: str | None = None) -> dict[str, Any]:
        """
        MGM MeteoUyarı'nın bugün ve yarın için yayınladığı uyarılar.

        Aynı duyuru farklı ilçeler için farklı seviyede olabilir; her seviye
        ayrı öğe olarak döner. `il`/`ilce` verilirse yalnızca o yeri kapsayan
        uyarılar ve ilçeler kalır. Sonuç en ağır seviyeden başlar.
        """
        plaka = self._il_kaydi(il)["plakaKodu"] if il else None
        try:
            katalog = {int(k["merkezId"]): k for k in self._ilce_katalogu() if k.get("merkezId")}
        except MGMWeatherError as exc:
            if ilce:
                raise
            # İle göre süzmek için ad gerekmez; uyarıyı adsız da olsa ver
            logger.warning("İlçe kataloğu alınamadı, uyarılar ilçe adı olmadan dönüyor: %s", exc)
            katalog = {}

        izinli: set[int] | None = None
        if ilce:
            izinli = {
                kod
                for kod, k in katalog.items()
                if (plaka is None or k.get("ilPlaka") == plaka) and self._ilce_adi_eslesir(k, ilce)
            }
            if not izinli:
                raise MGMYerBulunamadiError(f"'{ilce}' adında bir ilçe bulunamadı.")

        sonuc: dict[tuple[str, str], dict[str, Any]] = {}
        for yol, gun in _UYARI_GUNLERI:
            for ham in self._get(f"meteoalarm/{yol}", ttl_override=self._uyari_ttl()) or []:
                for anahtar, seviye, kod in UYARI_SEVIYELERI:
                    merkezler = [
                        int(m)
                        for m in (ham.get("towns") or {}).get(anahtar) or []
                        if (plaka is None or self._merkez_id_plakasi(int(m)) == plaka)
                        and (izinli is None or int(m) in izinli)
                    ]
                    if not merkezler:
                        continue
                    kimlik = (str(ham.get("_id")), seviye)
                    if kimlik in sonuc:  # iki günü de kapsayan uyarı iki listede de yer alır
                        sonuc[kimlik]["gunler"].append(gun)
                        continue
                    hadiseler = (ham.get("weather") or {}).get(anahtar) or []
                    sonuc[kimlik] = {
                        "id": ham.get("_id"),
                        "no": ham.get("alertNo"),
                        "seviye": seviye,
                        "seviyeKodu": kod,
                        "hadiseler": [{"kod": h, "ad": UYARI_HADISELERI.get(h, h)} for h in hadiseler],
                        "aciklama": (ham.get("text") or {}).get(anahtar),
                        "baslangic": ham.get("begin"),
                        "bitis": ham.get("end"),
                        "gunler": [gun],
                        "ilceler": [
                            {
                                "merkezId": m,
                                "il": (katalog.get(m) or {}).get("il"),
                                "ilce": (katalog.get(m) or {}).get("ilce"),
                            }
                            for m in merkezler
                        ],
                    }

        uyarilar = sorted(
            sonuc.values(), key=lambda u: (-u["seviyeKodu"], u["baslangic"] or "", u["id"] or "")
        )
        return {
            "enYuksekSeviye": uyarilar[0]["seviye"] if uyarilar else "yesil",
            "uyarilar": uyarilar,
            "kaynak": "mgm-meteouyari",
        }

    def _uyari_ttl(self) -> float:
        return self.cache_ttl_seconds if self.cache_ttl_seconds <= 0 else self.uyari_ttl_saniye
