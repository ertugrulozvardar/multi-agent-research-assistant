"""
ajan.py — Agent sınıfı (ADIM 2) + araç kullanımı ve ajan döngüsü (ADIM 3)

ADIM 2'de öğrendiklerimiz:
  - Her ajanın kendi adı, rolü, ayarları ve sayaçları var.
  - Hafıza ajana özeldir; paylaşmak istediğimizi açıkça aktarırız.
  - Sorun olduğunda hızlı ve yüksek sesle başarısız oluruz (fail fast).

ADIM 3'te eklenenler:
  - ARAÇLAR (tools): Ajan artık sadece metin üretmiyor, eylem yapabiliyor.
      * İstemci aracı (Arac): Kodu BİZİM bilgisayarımızda çalışır. Model "şu aracı
        şu parametrelerle çağır" der, çalıştıran biziz, sonucu modele biz geri veririz.
      * Sunucu aracı (web araması): Anthropic'in sunucusunda çalışır. Model arar,
        sonuçlar doğrudan cevabın içinde gelir; bizim bir şey çalıştırmamız gerekmez.
  - AJAN DÖNGÜSÜ: düşün -> araç çağır -> sonucu gör -> tekrar düşün ... -> bitir.
    Bir ajanı "sohbet botundan" ayıran şey bu döngüdür.
  - DÖNGÜ SINIRI (max_tur): Döngü sonsuza kadar sürebilir; her tur para demek.

ADIM 4'te eklenenler:
  - YAPILANDIRILMIŞ ÇIKTI: cikti_semasi ile ajan, kodun okuyabileceği JSON döndürür.
    calis_nesne() bu JSON'u Pydantic nesnesine çevirip kurallarını doğrular.
"""

import json
import os
from dataclasses import dataclass
from typing import Callable

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

load_dotenv()

VARSAYILAN_MODEL = os.getenv("MODEL", "claude-haiku-5-5")

# Tüm ajanlar tek bir istemciyi paylaşır.
_client = anthropic.Anthropic()

# Bir cevap max_tokens sınırına takılırsa, sınırı ikiye katlayarak bu tavana
# kadar otomatik tekrar deneriz. Tavan, sonsuz tırmanışa karşı bir frendir.
MAX_TOKENS_TAVANI = 16000

# Anthropic'in web arama aracının sürümü. Yeni sürüm çıktığında sadece burayı değiştiririz.
WEB_ARAMA_SURUMU = "web_search_20260318"


def web_arama_araci(max_kullanim: int = 3) -> dict:
    """Sunucu tarafı web arama aracının tanımını döndürür.

    max_kullanim: Bir turda en fazla kaç arama yapılabileceği. Her arama ücretli
                  olduğundan (1.000 aramada $10) bu bir maliyet freni.
    """
    return {
        "type": WEB_ARAMA_SURUMU,
        "name": "web_search",
        "max_uses": max_kullanim,
        "allowed_callers": ["direct"],  # Aramayı model doğrudan yapsın
    }


class AjanHatasi(Exception):
    """Bir ajan işini düzgün bitiremediğinde fırlatılır."""


# ---------------------------------------------------------------------------
# ADIM 4: Yapılandırılmış çıktı (JSON)
# ---------------------------------------------------------------------------
# Pydantic modelinden API'nin kabul ettiği JSON şemasını üretir. API'nin
# kuralları Pydantic'in ürettiğinden biraz farklı, o yüzden şemayı dönüştürüyoruz:
#   - Her nesnede "additionalProperties": false olmalı (fazladan alan yok)
#   - minimum/maximum, minLength/maxLength gibi sınırlar desteklenmiyor -> çıkarıyoruz
#     (bu sınırları cevap gelince Pydantic ile KENDİMİZ kontrol edeceğiz)
#   - İç içe modeller ($ref) yerinde açılıyor
_DESTEKLENMEYEN = {
    "title", "default", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "minLength", "maxLength", "minItems", "maxItems",
}


def json_semasi(model_sinifi: type[BaseModel]) -> dict:
    sema = model_sinifi.model_json_schema()
    tanimlar = sema.pop("$defs", {})

    def donustur(dugum):
        if isinstance(dugum, list):
            return [donustur(x) for x in dugum]
        if not isinstance(dugum, dict):
            return dugum
        if "$ref" in dugum:
            return donustur(tanimlar[dugum["$ref"].split("/")[-1]])
        yeni = {}
        for anahtar, deger in dugum.items():
            if anahtar == "properties":
                # Alan adlarına dokunma, sadece alanların şemalarını dönüştür
                yeni[anahtar] = {ad: donustur(alt) for ad, alt in deger.items()}
            elif anahtar not in _DESTEKLENMEYEN:
                yeni[anahtar] = donustur(deger)
        if yeni.get("type") == "object":
            yeni["additionalProperties"] = False
        return yeni

    return donustur(sema)


@dataclass
class Arac:
    """Bizim bilgisayarımızda çalışan bir araç (istemci aracı).

    Model sadece ad + açıklama + parametre şemasını görür. Aracın NE ZAMAN ve
    NASIL kullanılacağına bu açıklamaya bakarak karar verir. Yani açıklama da
    bir prompt'tur: ne kadar net olursa model aracı o kadar doğru kullanır.
    """

    ad: str
    aciklama: str
    parametreler: dict              # JSON Schema: hangi parametreler, hangi tipte
    fonksiyon: Callable[..., str]   # Gerçekte çalışacak Python fonksiyonu

    def tanim(self) -> dict:
        return {
            "name": self.ad,
            "description": self.aciklama,
            "input_schema": self.parametreler,
        }


def _url_normallestir(url: str) -> str:
    return url.strip().rstrip("/")


class Agent:
    def __init__(
        self,
        ad: str,
        rol: str,
        model: str | None = None,
        max_tokens: int = 8000,
        hafiza: bool = False,
        araclar: list[Arac] | None = None,
        sunucu_araclari: list[dict] | None = None,
        max_tur: int = 8,
        efor: str | None = None,
        cikti_semasi: type[BaseModel] | None = None,
        olay: Callable[[str, str, str, dict], None] | None = None,
    ):
        self.ad = ad
        # olay: Ajanın her adımını (LLM çağrısı, arama, araç, uyarı) dışarıya
        # bildiren fonksiyon. Terminalde sadece print edilir; arayüz bu
        # fonksiyonu vererek adımları canlı olarak ekranda gösterir.
        self.olay = olay
        self.rol = rol
        self.model = model or VARSAYILAN_MODEL
        # max_tokens bir ÜST SINIR, harcama değil: kullanılmayan token ödenmez.
        # Bu yüzden varsayılanı cömert tutuyoruz (düşünme + cevap sığsın).
        self.max_tokens = max_tokens
        # efor: "low" | "medium" | "high" ... Modelin ne kadar çaba (düşünme +
        # çıktı) harcayacağını söyler. None ise modelin varsayılanı kullanılır.
        # Düşük efor = daha ucuz ve hızlı, ama zor işlerde biraz daha az yetenekli.
        self.efor = efor
        # cikti_semasi: Verilirse ajan serbest metin yerine bu Pydantic modeline
        # uyan JSON döndürür (ADIM 4). Şemayı bir kez üretip saklıyoruz.
        self.cikti_semasi = cikti_semasi
        self._json_sema = json_semasi(cikti_semasi) if cikti_semasi else None
        self.hafiza = hafiza
        self.gecmis: list[dict] = []

        self.araclar = {a.ad: a for a in (araclar or [])}
        self.sunucu_araclari = sunucu_araclari or []
        self.max_tur = max_tur

        # Web aramalarında gerçekten görülen adresler. Modelin "kaynak" diye
        # verdiği adresleri bununla karşılaştırıp doğrulayacağız.
        self.gorulen_urller: set[str] = set()

        # Sayaçlar
        self.cagri_sayisi = 0
        self.girdi_token = 0
        self.cikti_token = 0
        self.dusunme_token = 0
        self.arama_sayisi = 0
        self.arac_cagri_sayisi = 0

    # ------------------------------------------------------------------ #
    # Yardımcılar
    # ------------------------------------------------------------------ #
    def _arac_tanimlari(self) -> list[dict]:
        return [a.tanim() for a in self.araclar.values()] + self.sunucu_araclari

    def _cagir(self, mesajlar: list[dict], max_tokens: int):
        """API'ye tek bir istek atar ve sayaçları günceller."""
        istek = dict(
            model=self.model,
            max_tokens=max_tokens,
            system=self.rol,
            messages=mesajlar,
        )
        tanimlar = self._arac_tanimlari()
        if tanimlar:
            istek["tools"] = tanimlar
        cikti_ayari = {}
        if self.efor:
            cikti_ayari["effort"] = self.efor
        if self._json_sema:
            cikti_ayari["format"] = {"type": "json_schema", "schema": self._json_sema}
        if cikti_ayari:
            istek["output_config"] = cikti_ayari

        yanit = _client.messages.create(**istek)

        detay = getattr(yanit.usage, "output_tokens_details", None)
        dusunme = (getattr(detay, "thinking_tokens", 0) or 0) if detay else 0
        sunucu = getattr(yanit.usage, "server_tool_use", None)
        arama = (getattr(sunucu, "web_search_requests", 0) or 0) if sunucu else 0

        self.cagri_sayisi += 1
        self.girdi_token += yanit.usage.input_tokens
        self.cikti_token += yanit.usage.output_tokens
        self.dusunme_token += dusunme
        self.arama_sayisi += arama

        self._bildir(
            "cagri",
            f"girdi={yanit.usage.input_tokens} çıktı={yanit.usage.output_tokens} "
            f"(düşünme={dusunme}) arama={arama} bitiş={yanit.stop_reason}",
            girdi=yanit.usage.input_tokens, cikti=yanit.usage.output_tokens,
            dusunme=dusunme, arama=arama, bitis=yanit.stop_reason,
        )
        return yanit

    def _bildir(self, tur: str, mesaj: str, **veri) -> None:
        """Bir olayı terminale yazar ve (varsa) dinleyiciye iletir."""
        isaret = {"web_arama": "🔎 ", "arac": "🔧 ", "uyari": "⚠️  "}.get(tur, "")
        print(f"   [{self.ad}] {isaret}{mesaj}")
        if self.olay:
            self.olay(self.ad, tur, mesaj, veri)

    def _sunucu_bloklarini_isle(self, yanit) -> None:
        """Web aramalarını loglar ve görülen URL'leri toplar."""
        for blok in yanit.content:
            if blok.type == "server_tool_use":
                sorgu = (getattr(blok, "input", None) or {}).get("query", "")
                self._bildir("web_arama", f"web araması: {sorgu}", sorgu=sorgu)
            elif blok.type == "web_search_tool_result":
                icerik = getattr(blok, "content", None)
                if isinstance(icerik, list):
                    for sonuc in icerik:
                        url = getattr(sonuc, "url", None)
                        if url:
                            self.gorulen_urller.add(_url_normallestir(url))
                else:
                    kod = getattr(icerik, "error_code", "bilinmiyor")
                    self._bildir("uyari", f"web araması hata verdi: {kod}")

    def _araci_calistir(self, blok) -> dict:
        """Modelin istediği istemci aracını çalıştırır, sonucu tool_result olarak döndürür."""
        self.arac_cagri_sayisi += 1
        girdi_ozet = json.dumps(blok.input, ensure_ascii=False)
        if len(girdi_ozet) > 120:
            girdi_ozet = girdi_ozet[:117] + "..."
        self._bildir("arac", f"{blok.name}({girdi_ozet})", arac=blok.name, girdi=blok.input)

        arac = self.araclar.get(blok.name)
        if arac is None:
            return {
                "type": "tool_result",
                "tool_use_id": blok.id,
                "content": f"Bilinmeyen araç: {blok.name}",
                "is_error": True,
            }
        try:
            sonuc = arac.fonksiyon(**blok.input)
            return {"type": "tool_result", "tool_use_id": blok.id, "content": str(sonuc)}
        except Exception as hata:
            # Programı çökertmek yerine hatayı MODELE bildiriyoruz.
            # Model çoğu zaman hatayı okuyup parametreleri düzelterek tekrar dener.
            self._bildir("uyari", f"araç hatası: {hata}")
            return {
                "type": "tool_result",
                "tool_use_id": blok.id,
                "content": f"Hata: {hata}",
                "is_error": True,
            }

    # ------------------------------------------------------------------ #
    # Ana metot: ajan döngüsü
    # ------------------------------------------------------------------ #
    def calis(self, gorev: str) -> str:
        """Ajana bir görev verir; gerekirse araç kullanarak çalışır, metin cevabı döndürür."""
        mesajlar = self.gecmis + [{"role": "user", "content": gorev}]
        limit = self.max_tokens

        for _ in range(self.max_tur):
            yanit = self._cagir(mesajlar, limit)

            # Sınıra takıldıysa: yarım cevabı geçmişe EKLEMEDEN, aynı isteği
            # daha büyük bir sınırla tekrar dene. Bedeli: yarım kalan çağrının
            # token'ları boşa gider. Bu yüzden varsayılan sınır baştan cömert.
            if yanit.stop_reason == "max_tokens" and limit < MAX_TOKENS_TAVANI:
                limit = min(limit * 2, MAX_TOKENS_TAVANI)
                self._bildir("uyari", f"max_tokens sınırına takıldı, {limit} ile tekrar deneniyor")
                continue

            self._sunucu_bloklarini_isle(yanit)

            # Modelin cevabını (araç çağrıları dahil) OLDUĞU GİBİ geçmişe ekliyoruz.
            # Model bir sonraki turda neyi neden istediğini buradan hatırlar.
            mesajlar.append({"role": "assistant", "content": yanit.content})

            if yanit.stop_reason == "tool_use":
                # Model bir (veya birden fazla) istemci aracı çağırmak istiyor.
                # Hepsini çalıştırıp sonuçlarını TEK bir mesajda geri gönderiyoruz.
                sonuclar = [
                    self._araci_calistir(b) for b in yanit.content if b.type == "tool_use"
                ]
                mesajlar.append({"role": "user", "content": sonuclar})
                continue

            if yanit.stop_reason == "pause_turn":
                # Sunucu uzun süren bir işi (ör. aramalar) yarıda bıraktı.
                # Cevabı değiştirmeden geri göndermek, kaldığı yerden devam ettirir.
                continue

            break  # end_turn, max_tokens, refusal...
        else:
            raise AjanHatasi(
                f"{self.ad}: {self.max_tur} turda işini bitiremedi (sonsuz döngü koruması)."
            )

        if yanit.stop_reason == "max_tokens":
            raise AjanHatasi(
                f"{self.ad}: tavan ({limit}) sınırına da takıldı, cevap eksik."
            )

        metin = "".join(b.text for b in yanit.content if b.type == "text")
        if not metin.strip():
            raise AjanHatasi(f"{self.ad}: boş cevap döndü (bitiş={yanit.stop_reason}).")

        if self.hafiza:
            self.gecmis += [
                {"role": "user", "content": gorev},
                {"role": "assistant", "content": metin},
            ]
        return metin

    def calis_nesne(self, gorev: str) -> BaseModel:
        """Ajanı çalıştırır, JSON cevabı Pydantic nesnesine çevirip DOĞRULAR.

        İki katmanlı güvence:
          1) API, cevabın şemanın YAPISINA uymasını garanti eder (alanlar, tipler).
          2) Pydantic, API'nin kontrol etmediği KURALLARI denetler (ör. puan 1-10 arası).
        """
        if self.cikti_semasi is None:
            raise ValueError(f"{self.ad} için cikti_semasi tanımlanmamış.")
        metin = self.calis(gorev)
        try:
            return self.cikti_semasi.model_validate_json(metin)
        except ValidationError as hata:
            raise AjanHatasi(f"{self.ad}: çıktı şemaya uymadı:\n{hata}") from hata

    def url_goruldu_mu(self, url: str) -> bool:
        return _url_normallestir(url) in self.gorulen_urller

    def sifirla(self):
        """Hafızayı temizler (yeni bir kullanıcı/görev için)."""
        self.gecmis = []

    def __repr__(self):
        return f"Agent(ad={self.ad!r}, model={self.model!r})"
