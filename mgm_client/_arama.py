from __future__ import annotations

import contextlib
import difflib
import re
from typing import Any

import requests

from ._constants import _tr_normalize, logger
from ._errors import MGMWeatherError
from .iller import TURKIYE_ILLERI

# Dış servislere giden ve cache anahtarına giren koordinatın ondalık basamağı.
# Telefon GPS'i aynı yerde dururken bile 5.-7. basamakta oynar; ham koordinatla
# cache isabeti neredeyse hiç olmaz. 3 basamak ≈ 110 m, hava durumu için yeterli.
KONUM_KOORDINAT_BASAMAK = 3
# Türkiye'yi pay bırakarak saran kutu; dışındaki noktalar MGM'ye sorulmaz
TURKIYE_KUTUSU = (35.5, 42.5, 25.5, 45.0)  # enlem min/max, boylam min/max
# MGM en yakın merkezi döner; bundan uzaktaysa nokta Türkiye dışı/açık deniz sayılır
KONUM_MAX_MESAFE_KM = 50.0


class _AramaMixin:
    """Serbest metin/koordinat cozumleme, birlesik hava_durumu()."""

    def _il_yakin_eslesme(self, token: str) -> str | None:
        """
        Verilen kelimeyi 81 il listesindeki en yakın ile eşler (typo
        toleranslı). Önce tam normalize eşleşmeye bakar, olmazsa stdlib
        difflib ile yakın eşleşme dener. 81 sabit string üzerinde
        çalıştığı için ağır bir NLP/ML kütüphanesi gerekmez, difflib
        fazlasıyla yeterli. Eşleşme yeterince güçlü değilse None döner.
        """
        hedef = _tr_normalize(token)
        il_map = {_tr_normalize(kayit["il"]): kayit["il"] for kayit in TURKIYE_ILLERI}
        if hedef in il_map:
            return il_map[hedef]
        yakinlar = difflib.get_close_matches(hedef, il_map.keys(), n=1, cutoff=0.75)
        return il_map[yakinlar[0]] if yakinlar else None

    @staticmethod
    def _sorguyu_parcala(sorgu: str) -> list[str]:
        """'kadikoy/istanbul', 'kadikoy, istanbul', 'istanbul kadikoy' gibi
        serbest metin girdilerini parçalara ayırır."""
        parcalar = re.split(r"[/,]+|\s+", sorgu.strip())
        return [p for p in parcalar if p]

    def _open_meteo_geocode(self, sorgu: str, adet: int = 5) -> list[dict[str, Any]]:
        """
        Serbest metin bir yer adını (mahalle, semt, önemli bina/kurum adı
        dahil) key gerektirmeyen Open-Meteo Geocoding API'siyle koordinata
        çözer. akilli_yer_bul()'un ilk iki katmanı (tam eşleşme, il+ilçe
        parçalama) sonuç veremediğinde son çare olarak kullanılır.
        """
        params = {"name": sorgu, "count": adet, "language": "tr", "format": "json"}
        cache_key = self._cache_key("open-meteo-geocode", params)

        def loader() -> list[dict[str, Any]]:
            try:
                resp = self.session.get(
                    self.OPEN_METEO_GEOCODE_URL, params=params, timeout=self.timeout
                )
                resp.raise_for_status()
                return resp.json().get("results") or []
            except (requests.RequestException, ValueError) as exc:
                raise MGMWeatherError(
                    f"Open-Meteo geocoding servisinden veri alınamadı: {exc}"
                ) from exc

        return self._cached_get(cache_key, loader)

    def _ilceleri_bul(
        self, ad: str, il: str | None = None, yakin: bool = False
    ) -> list[dict[str, Any]]:
        """MGM ilçe kataloğunda ada göre arar: tam eşleşme ya da `yakin` ile
        en benzer ad. Aynı adlı ilçelerin hepsi döner (ör. Ereğli: Konya ve
        Zonguldak). Katalog alınamazsa boş liste döner."""
        try:
            katalog = self._ilce_katalogu()
        except MGMWeatherError:
            return []
        if il:
            katalog = [k for k in katalog if _tr_normalize(str(k.get("il"))) == _tr_normalize(il)]
        hedef = _tr_normalize(ad)
        if yakin:
            adlar = {_tr_normalize(str(k.get("ilce"))) for k in katalog}
            benzer = difflib.get_close_matches(hedef, adlar, n=1, cutoff=0.75)
            if not benzer:
                return []
            hedef = benzer[0]
        return [k for k in katalog if _tr_normalize(str(k.get("ilce"))) == hedef]

    @staticmethod
    def _ilce_sonucu(sorgu: str, ilceler: list[dict[str, Any]], yontem: str) -> dict[str, Any]:
        """Tek ilçeyse çözüldü, aynı adlı birden çok ilçeyse belirsiz döner."""
        if len(ilceler) > 1:
            return {
                "durum": "belirsiz",
                "sorgu": sorgu,
                "secenekler": [
                    {
                        "yer": k.get("ilce"),
                        "il": k.get("il"),
                        "ulke": "Türkiye",
                        "enlem": k.get("enlem") or None,
                        "boylam": k.get("boylam") or None,
                    }
                    for k in ilceler
                ],
            }
        il, ilce = ilceler[0].get("il"), str(ilceler[0].get("ilce"))
        # "Rize Merkez" gibi merkez ilçeler ilin varsayılan istasyonudur
        merkez = _tr_normalize(ilce) in {"merkez", f"{_tr_normalize(str(il))} merkez"}
        return {"durum": "cozuldu", "yontem": yontem, "il": il, "ilce": None if merkez else ilce}

    def _il_ve_ilceye_parcala(self, parcalar: list[str], tam_il: bool) -> dict[str, Any] | None:
        """Parçalardan biri il, kalanı ilçe adayı. `tam_il` ise il adında yazım
        hatası kabul edilmez."""
        for i, parca in enumerate(parcalar):
            il = self._il_yakin_eslesme(parca)
            if not il or (tam_il and _tr_normalize(il) != _tr_normalize(parca)):
                continue
            aday = " ".join(p for j, p in enumerate(parcalar) if j != i).strip()
            bulunan = self._ilceleri_bul(aday, il) or self._ilceleri_bul(aday, il, yakin=True)
            if bulunan:
                return self._ilce_sonucu(aday, bulunan[:1], "il-ilce-parcalama")
            try:
                istasyon = self.ilce_istasyonu(il, aday)
            except MGMWeatherError:
                continue
            return {
                "durum": "cozuldu",
                "yontem": "il-ilce-parcalama",
                "il": il,
                "ilce": istasyon.get("ilce", aday),
            }
        return None

    def akilli_yer_bul(self, sorgu: str) -> dict[str, Any]:
        """
        Serbest metin bir sorguyu ("kadıköy", "kadikoy/istanbul",
        "maslak itü" gibi) bir yere çözümlemeye çalışır. Katmanlı çalışır,
        her katman bir öncekinin çözemediği durumda devreye girer:

        1. **Tam eşleşme.** Sorgu bir il ya da MGM kataloğundaki bir ilçe
           adıyla birebir aynıdır. İlçe yazım toleransından önce denenir;
           yoksa "Ümraniye" Osmaniye'ye, "Kaş" Kars'a benzetilirdi.
        2. **Parçalama.** Sorgu '/', ',' ya da boşlukla bölünür; bir parça il,
           kalanı ilçedir.
        3. **Yazım toleransı.** En benzer il ya da ilçe adı.
        4. **Geocoding.** Mahalle, semt gibi MGM'de olmayan yerler için
           Open-Meteo geocoding. Bulunan yer MGM'de yoksa o koordinatla
           Open-Meteo'dan hava durumu döndürülür.

        Dönüş sözlüğü her zaman bir `durum` alanı içerir:
        - `"cozuldu"`: `il`/`ilce` (ya da doğrudan `enlem`/`boylam`) ve
          `yontem` doludur.
        - `"belirsiz"`: aynı adda birden fazla makul yer var. `secenekler`
          doludur, tahmin yürütülmedi.
        - `"bulunamadi"`: hiçbir katman bir sonuç üretemedi.
        """
        sorgu = (sorgu or "").strip()
        if not sorgu:
            return {"durum": "bulunamadi", "sorgu": sorgu}

        # Katman 1: birebir il ya da ilçe adı
        il = self._il_yakin_eslesme(sorgu)
        if il and _tr_normalize(il) == _tr_normalize(sorgu):
            return {"durum": "cozuldu", "yontem": "il-eslesme", "il": il, "ilce": None}
        ilceler = self._ilceleri_bul(sorgu)
        if ilceler:
            return self._ilce_sonucu(sorgu, ilceler, "ilce-eslesme")

        # Katman 2: il adı doğru yazılmış il+ilçe
        parcalar = self._sorguyu_parcala(sorgu)
        if len(parcalar) >= 2 and (sonuc := self._il_ve_ilceye_parcala(parcalar, tam_il=True)):
            return sonuc

        # Katman 3: yazım toleransı, il ve ilçe adları birlikte yarışır
        ilceler = self._ilceleri_bul(sorgu, yakin=True)
        hedef = _tr_normalize(sorgu)

        def benzerlik(ad: str | None) -> float:
            return difflib.SequenceMatcher(None, _tr_normalize(ad), hedef).ratio() if ad else 0.0

        if il and (not ilceler or benzerlik(il) >= benzerlik(str(ilceler[0].get("ilce")))):
            return {"durum": "cozuldu", "yontem": "il-eslesme", "il": il, "ilce": None}
        if ilceler:
            return self._ilce_sonucu(sorgu, ilceler, "ilce-eslesme")
        if len(parcalar) >= 2 and (sonuc := self._il_ve_ilceye_parcala(parcalar, tam_il=False)):
            return sonuc

        # Katman 4: geocoding ("maslak itü" gibi MGM'de olmayan yerler)
        try:
            adaylar = self._open_meteo_geocode(sorgu)
        except MGMWeatherError:
            adaylar = []

        if not adaylar:
            # GeoNames'te "maslak itü" gibi birleşik bir kayıt yoktur.
            # Kelimeleri tek tek deneyin sonra ilk sonuç veren
            # kelimeyi kullanın. 2 karakterden kısa kelimeler atlanır.
            for parca in self._sorguyu_parcala(sorgu):
                if len(parca) < 3:
                    continue
                try:
                    parca_adaylari = self._open_meteo_geocode(parca)
                except MGMWeatherError:
                    parca_adaylari = []
                if parca_adaylari:
                    adaylar = parca_adaylari
                    break

        tr_adaylar = [a for a in adaylar if a.get("country_code") == "TR"]
        adaylar = tr_adaylar or adaylar
        if not adaylar:
            return {"durum": "bulunamadi", "sorgu": sorgu}

        # İlk birkaç aday farklı illere yayılıyorsa gerçekten belirsiz
        # demektir, tahmin yürütmek yerine seçenek sunuyoruz.
        farkli_iller = {a.get("admin1") for a in adaylar[:3] if a.get("admin1")}
        if len(farkli_iller) > 1:
            return {
                "durum": "belirsiz",
                "sorgu": sorgu,
                "secenekler": [
                    {
                        "yer": a.get("name"),
                        "il": a.get("admin1"),
                        "ulke": a.get("country"),
                        "enlem": a.get("latitude"),
                        "boylam": a.get("longitude"),
                    }
                    for a in adaylar[:5]
                ],
            }

        en_iyi = adaylar[0]
        il_adayi = en_iyi.get("admin1")
        yer_adi = en_iyi.get("name")
        if il_adayi and yer_adi:
            il = self._il_yakin_eslesme(il_adayi)
            if il:
                try:
                    istasyon = self.ilce_istasyonu(il, yer_adi)
                    return {
                        "durum": "cozuldu",
                        "yontem": "geocoding-mgm",
                        "il": il,
                        "ilce": istasyon.get("ilce", yer_adi),
                    }
                except MGMWeatherError:
                    pass

        # MGM'de çözülemedi ama geocoding bir koordinat verdi ise doğrudan Open-Meteo'ya düşer.
        enlem, boylam = en_iyi.get("latitude"), en_iyi.get("longitude")
        if enlem is not None and boylam is not None:
            return {
                "durum": "cozuldu",
                "yontem": "geocoding-dogrudan",
                "il": il_adayi,
                "ilce": yer_adi,
                "enlem": enlem,
                "boylam": boylam,
            }

        return {"durum": "bulunamadi", "sorgu": sorgu}



    def hava_durumu(self, il: str, ilce: str | None = None) -> dict[str, Any]:
        """
        Verilen il/ilçe için güncel durum + 5 günlük tahmini tek seferde
        toplayıp döndüren üst düzey yardımcı fonksiyon.
        """
        istasyon = self.ilce_istasyonu(il, ilce)
        return self._hava_durumu_istasyondan({"il": il, **istasyon})

    def _hava_durumu_istasyondan(self, istasyon: dict[str, Any]) -> dict[str, Any]:
        """hava_durumu()'nun, MGM istasyon kaydı elde olduğunda çalışan kısmı."""
        istasyon_id = istasyon.get("istasyonId") or istasyon.get("merkezId")

        sonuc: dict[str, Any] = {
            "il": istasyon.get("il"),
            "ilce": istasyon.get("ilce"),
            "istasyonId": istasyon_id,
            "enlem": istasyon.get("enlem") or istasyon.get("lat"),
            "boylam": istasyon.get("boylam") or istasyon.get("lon"),
        }
        sonuc["guncel"] = self.guncel_durum_yedekli(istasyon_id, sonuc["enlem"], sonuc["boylam"])

        # Tahmin için fallback yok (bilinçli kapsam dışı, bkz.
        # guncel_durum_yedekli docstring'i) ama MGM çökükken en azından
        # "guncel" alanının (fallback ile) döndüğü bir yanıtı MGM'nin
        # tahmin uç noktası tek başına çökertmesin diye tolere ediyoruz.
        try:
            sonuc["tahmin"] = self.gunluk_tahmin(self.tahmin_istasyon_id(istasyon))
        except MGMWeatherError:
            sonuc["tahmin"] = []

        try:
            if sonuc["enlem"] and sonuc["boylam"]:
                sonuc.update(self.gun_dogumu_batimi(sonuc["enlem"], sonuc["boylam"]))
        except MGMWeatherError:
            pass

        # Ay evresi yerel hesaplandığı için harici servise bağımlı değil
        with contextlib.suppress(Exception):
            sonuc["ayEvresi"] = self.ay_evresi()

        return sonuc

    def hava_durumu_akilli(self, sorgu: str) -> dict[str, Any]:
        """
        `/ara` uç noktasının üst düzey yardımcı fonksiyonu: akilli_yer_bul()
        ile serbest metin sorguyu çözüp hava durumunu döner.

        - "cozuldu" ise hava_durumu()'nun döndürdüğü sözlüğe `durum`,
          `sorgu`, `yontem` alanları eklenerek döner (MGM istasyonuna
          çözüldüyse tam hava_durumu() yanıtı, sadece koordinat çözüldüyse
          (örn. "Maslak" gibi resmi ilçe olmayan bir yer) Open-Meteo'dan
          yalnızca güncel durum, tahmin boş liste).
        - "belirsiz" ise hava durumu getirmeden seçenek listesini döner.
          çağıran kullanıcıya seçim yaptırmalı.
        - Hiçbir şey çözülemezse MGMWeatherError fırlatır.
        """
        sonuc = self.akilli_yer_bul(sorgu)
        if sonuc["durum"] == "bulunamadi":
            raise MGMWeatherError(f"'{sorgu}' herhangi bir yere çözümlenemedi.")
        if sonuc["durum"] == "belirsiz":
            return sonuc

        if sonuc["yontem"] == "geocoding-dogrudan":
            guncel = self._open_meteo_guncel_durum(sonuc["enlem"], sonuc["boylam"])
            guncel["kaynak"] = "open-meteo"
            return {
                "durum": "cozuldu",
                "sorgu": sorgu,
                "yontem": sonuc["yontem"],
                "il": sonuc.get("il"),
                "ilce": sonuc.get("ilce"),
                "enlem": sonuc["enlem"],
                "boylam": sonuc["boylam"],
                "guncel": guncel,
                "tahmin": [],
            }

        veri = self.hava_durumu(sonuc["il"], sonuc.get("ilce"))
        veri["durum"] = "cozuldu"
        veri["sorgu"] = sorgu
        veri["yontem"] = sonuc["yontem"]
        return veri



    def _mgm_konum_istasyonu(self, enlem: float, boylam: float) -> dict[str, Any] | None:
        """Koordinata en yakın MGM merkezinin istasyon kaydı. Nokta Türkiye
        dışındaysa ya da en yakın merkez uzaktaysa None döner."""
        enlem_min, enlem_max, boylam_min, boylam_max = TURKIYE_KUTUSU
        if not (enlem_min <= enlem <= enlem_max and boylam_min <= boylam <= boylam_max):
            return None
        kayit = self._get("merkezler/lokasyon", {"enlem": enlem, "boylam": boylam})
        if isinstance(kayit, list):
            kayit = kayit[0] if kayit else None
        if not kayit or not kayit.get("merkezId"):
            return None
        # Bazı ilçelerin koordinatı 0 gelir; o durumda mesafe denetlenemez
        if kayit.get("enlem") and kayit.get("boylam"):
            mesafe = self._haversine_km(enlem, boylam, float(kayit["enlem"]), float(kayit["boylam"]))
            if mesafe > KONUM_MAX_MESAFE_KM:
                return None
        return kayit

    def hava_durumu_konum(self, enlem: float, boylam: float) -> dict[str, Any]:
        """
        Koordinata en yakın MGM merkezinin hava durumu. Nokta MGM kapsamı
        dışındaysa ya da MGM'ye ulaşılamazsa Open-Meteo'nun o noktadaki anlık
        durumuna düşer. Dışarıya ~110 m hassasiyete yuvarlanmış koordinat gider.
        """
        # `+ 0.0`: round(-0.0004, 3) == -0.0 olur ve anahtarda 0.0'dan farklı çıkar.
        sorgu_enlem = round(enlem, KONUM_KOORDINAT_BASAMAK) + 0.0
        sorgu_boylam = round(boylam, KONUM_KOORDINAT_BASAMAK) + 0.0
        try:
            istasyon = self._mgm_konum_istasyonu(sorgu_enlem, sorgu_boylam)
            if istasyon:
                veri = self._hava_durumu_istasyondan(istasyon)
                veri["durum"] = "cozuldu"
                veri["yontem"] = "mgm-konum"
                return veri
        except MGMWeatherError as exc:
            logger.warning("MGM konum sorgusu başarısız, Open-Meteo kullanılıyor: %s", type(exc).__name__)

        guncel = self._open_meteo_guncel_durum(sorgu_enlem, sorgu_boylam)
        guncel["kaynak"] = "open-meteo"
        return {
            "durum": "cozuldu",
            "yontem": "open-meteo-dogrudan",
            "il": None,
            "ilce": None,
            "enlem": enlem,
            "boylam": boylam,
            "guncel": guncel,
            "tahmin": [],
        }
