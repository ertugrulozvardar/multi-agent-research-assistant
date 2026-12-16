"""
ADIM 4 — Yapılandırılmış çıktı: ajanlar kodun okuyabileceği JSON döndürür

3. adımdan farklar:
  1) Planlayıcı numaralı liste yerine JSON döndürüyor -> kırılgan regex gitti
  2) Eleştirmen artık NOTLARI da görüyor ve her iddiayı notlarla karşılaştırıyor
     (3. adımda notları görmediği için tahmin yürütüyordu)
  3) Eleştirmen'in cevabı JSON: puanlar ve sorunlar listesi
     -> kod bu puanlara bakıp KARAR verebiliyor (7. adımdaki döngünün temeli)
  4) Sonuç kayitlar/son_rapor.json dosyasına kaydediliyor
     (8. adımdaki eval ve 9. adımdaki arayüz bu dosya biçimini kullanacak)

Neden JSON? Serbest metin insan içindir; ajanlar arası veri ise program
içindir. Program "puan 3 mü 7 mi?" sorusunu metinden güvenilir şekilde okuyamaz.

Çalıştırma:  python adim4_yapilandirilmis.py
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ajan import Agent, AjanHatasi, Arac, web_arama_araci

KAYIT_DOSYASI = Path("kayitlar/son_arastirma.json")
RAPOR_DOSYASI = Path("kayitlar/son_rapor.json")

# Rapor bu eşiğin altında puan alırsa "kalite kontrolünden geçemedi" diyeceğiz.
KALITE_ESIGI = 7


# ---------------------------------------------------------------------------
# 1) Şemalar: ajanların döndüreceği verinin "sözleşmesi"
#    description metinleri modele gider, yani bunlar da birer prompt.
#    Field(ge=1, le=10) gibi kurallar API'ye gitmez (desteklenmiyor);
#    onları cevap gelince Pydantic kontrol eder. Bu yüzden kuralı açıklamaya da yazıyoruz.
# ---------------------------------------------------------------------------

class Plan(BaseModel):
    alt_sorular: list[str] = Field(
        min_length=2, max_length=5,
        description="Konuyu farklı yönlerden ele alan, web'de araştırılabilir 3 alt soru",
    )


class Sorun(BaseModel):
    iddia: str = Field(description="Raporda sorunlu olan cümle veya iddia (kısa)")
    kaynak_no: int = Field(description="İlgili notun numarası; bir nota bağlı değilse 0")
    tur: Literal["nota_sadik_degil", "kaynaksiz", "zayif_kaynak", "diger"] = Field(
        description="nota_sadik_degil: rapor notun söylemediği bir şey söylüyor; "
                    "kaynaksiz: iddianın yanında [no] yok; "
                    "zayif_kaynak: not birincil kaynak değil (haber derleyici, blog, satıcı anketi); "
                    "diger: başka bir sorun",
    )
    aciklama: str = Field(description="Sorunun bir cümlelik açıklaması")

    # API enum değerlerinin büyük/küçük harfini garanti etmiyor.
    # "Kaynaksiz" gelirse reddetmek yerine küçük harfe çeviriyoruz.
    @field_validator("tur", mode="before")
    @classmethod
    def _kucuk_harf(cls, deger):
        return deger.lower() if isinstance(deger, str) else deger


class Degerlendirme(BaseModel):
    nota_sadakat: int = Field(ge=1, le=10, description="1-10 arası: rapor notlara ne kadar sadık")
    kaynak_kalitesi: int = Field(ge=1, le=10, description="1-10 arası: notların kaynakları ne kadar birincil ve güvenilir")
    kapsam: int = Field(ge=1, le=10, description="1-10 arası: konu ne kadar kapsamlı ele alınmış")
    netlik: int = Field(ge=1, le=10, description="1-10 arası: rapor ne kadar açık ve düzenli")
    sorunlar: list[Sorun] = Field(description="Bulunan somut sorunlar; en önemli 5 tanesi")
    oneriler: list[str] = Field(description="En önemli 3 düzeltme önerisi")

    def en_dusuk_puan(self) -> int:
        return min(self.nota_sadakat, self.kaynak_kalitesi, self.kapsam, self.netlik)


# ---------------------------------------------------------------------------
# 2) Kaynak defteri ve istemci aracı (3. adımla aynı)
# ---------------------------------------------------------------------------

class KaynakDefteri:
    def __init__(self):
        self.notlar: list[dict] = []

    def kaydet(self, baslik: str, url: str, bulgu: str) -> str:
        if not url.startswith("http"):
            raise ValueError("url 'http' ile başlamalı, arama sonucundaki tam adresi yaz.")
        if len(bulgu) < 20:
            raise ValueError("bulgu çok kısa, en az bir tam cümle yaz.")
        no = len(self.notlar) + 1
        self.notlar.append({"no": no, "baslik": baslik, "url": url, "bulgu": bulgu})
        return f"Kaydedildi: [{no}]"


defter = KaynakDefteri()

kaynak_kaydet = Arac(
    ad="kaynak_kaydet",
    aciklama=(
        "Web aramasında bulduğun önemli BİR bilgiyi kaynağıyla birlikte kaydeder. "
        "Her önemli bulgu için ayrı ayrı çağır. url, arama sonuçlarında gerçekten "
        "gördüğün tam adres olmalı; asla adres uydurma."
    ),
    parametreler={
        "type": "object",
        "properties": {
            "baslik": {"type": "string", "description": "Kaynağın (sayfanın) başlığı"},
            "url": {"type": "string", "description": "Kaynağın tam adresi"},
            "bulgu": {
                "type": "string",
                "description": "Bu kaynaktan öğrenilen bilgi; 1-2 cümle, kendi cümlelerinle. "
                               "Sayı veya iddia varsa tarihini de yaz.",
            },
        },
        "required": ["baslik", "url", "bulgu"],
    },
    fonksiyon=defter.kaydet,
)


# ---------------------------------------------------------------------------
# 3) Ekip
# ---------------------------------------------------------------------------

planlayici = Agent(
    ad="Planlayıcı",
    rol=(
        "Sen bir araştırma planlayıcısısın. <konu> etiketindeki konuyu, birbirinden "
        "farklı yönlere bakan, web'de araştırılabilir 3 alt soruya bölersin."
    ),
    efor="low",
    cikti_semasi=Plan,  # Artık numaralı liste değil, JSON
)

arastirmaci = Agent(
    ad="Araştırmacı",
    rol=(
        "Sen bir araştırmacısın. <alt_soru> etiketindeki soruyu web'de arayarak "
        "cevaplarsın. En fazla 3 arama yap. Bulduğun her önemli bilgiyi kaynak_kaydet "
        "aracıyla ayrı ayrı kaydet (2-4 kayıt yeterli). Mümkünse birincil kaynakları "
        "(resmi kurum, şirketin kendi duyurusu, makale) haber derleyici sitelere tercih et. "
        "Kayıtları bitirince 2-3 cümlelik kısa bir özet yaz."
    ),
    araclar=[kaynak_kaydet],
    sunucu_araclari=[web_arama_araci(max_kullanim=3)],
    max_tur=10,
)

yazar = Agent(
    ad="Yazar",
    rol=(
        "Sen bir rapor yazarısın. <konu> hakkında Türkçe, en fazla 500 kelimelik bir rapor "
        "yazarsın. YALNIZCA <notlar> etiketindeki bilgileri kullan; notlarda olmayan "
        "bilgi, sayı veya tarih ekleme. Her bilgiden sonra kaynağını [no] şeklinde belirt. "
        "Notta 'doğrulanmalı' gibi bir çekince varsa ya bu çekinceyi rapora taşı ya da "
        "o bilgiyi kullanma. Rapor kısa başlıklı bölümlerden ve 2 cümlelik bir sonuçtan "
        "oluşsun. En sonda 'Kaynaklar' başlığı altında kullandığın notları "
        "'[no] başlık - url' biçiminde listele."
    ),
    efor="low",
)

elestirmen = Agent(
    ad="Eleştirmen",
    rol=(
        "Sen titiz bir editörsün. <rapor> etiketindeki raporu, <notlar> etiketindeki "
        "araştırma notlarıyla karşılaştırarak değerlendirirsin.\n"
        "- Raporun her iddiasını ilgili [no] notuyla karşılaştır: not bunu gerçekten söylüyor mu?\n"
        "- Kaynakların türüne bak: resmi kurum/şirket duyurusu/makale mi, yoksa haber "
        "derleyici, blog veya satıcı anketi mi?\n"
        "- ÖNEMLİ: Kendi bilginle notları yalanlamaya çalışma. Senin bilgin eski olabilir; "
        "notlar güncel web aramalarından geliyor. Senin işin raporun notlara sadakatini "
        "ve kaynak kalitesini denetlemek."
    ),
    cikti_semasi=Degerlendirme,  # Serbest metin değil, puanlar + sorun listesi
)

EKIP = [planlayici, arastirmaci, yazar, elestirmen]


# ---------------------------------------------------------------------------
# 4) Kayıt yardımcıları
# ---------------------------------------------------------------------------

def arastirmayi_kaydet(konu: str, plan: list[str], notlar: list[dict]) -> None:
    KAYIT_DOSYASI.parent.mkdir(exist_ok=True)
    veri = {"konu": konu, "plan": plan, "notlar": notlar}
    KAYIT_DOSYASI.write_text(json.dumps(veri, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"   💾 Araştırma kaydedildi: {KAYIT_DOSYASI}")


def kayitli_arastirma(konu: str) -> dict | None:
    if not KAYIT_DOSYASI.exists():
        return None
    veri = json.loads(KAYIT_DOSYASI.read_text(encoding="utf-8"))
    return veri if veri.get("konu") == konu else None


def notlari_metne_cevir(notlar: list[dict]) -> str:
    return "\n".join(
        f"[{n['no']}] {n['baslik']} ({n['url']}): {n['bulgu']}" for n in notlar
    )


# ---------------------------------------------------------------------------
# 5) Akış
# ---------------------------------------------------------------------------

def arastir(konu: str) -> dict:
    kayit = kayitli_arastirma(konu)
    if kayit and input(
        f"Bu konu için kayıtlı araştırma var ({len(kayit['notlar'])} not). "
        "Aramadan tekrar kullanılsın mı? (e/h): "
    ).strip().lower() == "e":
        defter.notlar = kayit["notlar"]
        print("   ♻️  Kayıtlı araştırma kullanılıyor, web araması yapılmayacak.")
    else:
        print("\n[1/4] Planlayıcı alt soruları çıkarıyor...")
        plan: Plan = planlayici.calis_nesne(f"<konu>{konu}</konu>")
        # Regex yok: alt sorular doğrudan bir Python listesi
        for i, soru in enumerate(plan.alt_sorular, 1):
            print(f"      {i}. {soru}")

        for i, soru in enumerate(plan.alt_sorular, 1):
            print(f"\n[2/4] Araştırmacı {i}/{len(plan.alt_sorular)}: {soru[:90]}")
            arastirmaci.calis(f"<konu>{konu}</konu>\n<alt_soru>{soru}</alt_soru>")

        for n in defter.notlar:
            n["dogrulandi"] = arastirmaci.url_goruldu_mu(n["url"])
        arastirmayi_kaydet(konu, plan.alt_sorular, defter.notlar)

    dogrulanan = [n for n in defter.notlar if n.get("dogrulandi")]
    print(
        f"\n   {len(defter.notlar)} not var, "
        f"{len(dogrulanan)} tanesinin adresi arama sonuçlarında doğrulandı."
    )
    if not dogrulanan:
        raise AjanHatasi("Doğrulanmış kaynak yok; uydurma riskine karşı rapor yazılmayacak.")
    notlar_metni = notlari_metne_cevir(dogrulanan)

    print("\n[3/4] Yazar raporu notlardan yazıyor...")
    rapor = yazar.calis(f"<konu>{konu}</konu>\n\n<notlar>\n{notlar_metni}\n</notlar>")

    print("\n[4/4] Eleştirmen raporu notlarla karşılaştırıyor...")
    degerlendirme: Degerlendirme = elestirmen.calis_nesne(
        f"<konu>{konu}</konu>\n\n<notlar>\n{notlar_metni}\n</notlar>\n\n<rapor>\n{rapor}\n</rapor>"
    )

    # Sonucu makinenin okuyabileceği biçimde sakla
    RAPOR_DOSYASI.parent.mkdir(exist_ok=True)
    RAPOR_DOSYASI.write_text(
        json.dumps(
            {"konu": konu, "rapor": rapor, "degerlendirme": degerlendirme.model_dump()},
            ensure_ascii=False, indent=2,
        ),
        encoding="utf-8",
    )
    print(f"   💾 Rapor ve değerlendirme kaydedildi: {RAPOR_DOSYASI}")
    return {"rapor": rapor, "degerlendirme": degerlendirme}


def degerlendirmeyi_yazdir(d: Degerlendirme) -> None:
    print("\n" + "=" * 72 + "\nELEŞTİRMEN (JSON'dan okundu)\n" + "=" * 72)
    for ad, puan in [("Notlara sadakat", d.nota_sadakat), ("Kaynak kalitesi", d.kaynak_kalitesi),
                     ("Kapsam", d.kapsam), ("Netlik", d.netlik)]:
        print(f"  {ad:<17} {'█' * puan}{'░' * (10 - puan)} {puan}/10")

    print(f"\n  Sorunlar ({len(d.sorunlar)}):")
    for s in d.sorunlar:
        no = f"[{s.kaynak_no}]" if s.kaynak_no else "[-]"
        print(f"   • {no} {s.tur}: {s.aciklama}")

    # Türlere göre sayım: JSON olmasaydı bunu güvenilir şekilde yapamazdık
    sayim: dict[str, int] = {}
    for s in d.sorunlar:
        sayim[s.tur] = sayim.get(s.tur, 0) + 1
    print(f"  Sorun türleri: {sayim}")

    print("\n  Öneriler:")
    for o in d.oneriler:
        print(f"   - {o}")

    # Kod artık puana bakıp KARAR verebiliyor. 7. adımda bu karar
    # "raporu Yazar'a geri gönder" olacak.
    if d.en_dusuk_puan() < KALITE_ESIGI:
        print(f"\n  ⚠️  Kalite kontrolünden GEÇEMEDİ (en düşük puan {d.en_dusuk_puan()} < {KALITE_ESIGI})")
    else:
        print(f"\n  ✅ Kalite kontrolünden geçti (tüm puanlar ≥ {KALITE_ESIGI})")


def maliyet_tablosu():
    print("\n" + "=" * 72)
    print(f"{'Ajan':<12}{'Çağrı':>7}{'Girdi':>10}{'Çıktı':>9}{'Düşünme':>9}{'Arama':>7}{'Araç':>6}")
    print("-" * 72)
    for a in EKIP:
        print(f"{a.ad:<12}{a.cagri_sayisi:>7}{a.girdi_token:>10}{a.cikti_token:>9}"
              f"{a.dusunme_token:>9}{a.arama_sayisi:>7}{a.arac_cagri_sayisi:>6}")
    print("-" * 72)
    print(f"{'TOPLAM':<12}{sum(a.cagri_sayisi for a in EKIP):>7}"
          f"{sum(a.girdi_token for a in EKIP):>10}{sum(a.cikti_token for a in EKIP):>9}"
          f"{sum(a.dusunme_token for a in EKIP):>9}{sum(a.arama_sayisi for a in EKIP):>7}"
          f"{sum(a.arac_cagri_sayisi for a in EKIP):>6}")
    print("=" * 72)


if __name__ == "__main__":
    konu = input("Araştırma konusu (boş bırakırsan örnek konu): ").strip()
    if not konu:
        konu = "Türkiye'de elektrikli araçların geleceği"

    try:
        sonuc = arastir(konu)
    except AjanHatasi as hata:
        print(f"\n❌ Akış durdu: {hata}")
    else:
        print("\n" + "=" * 72 + "\nRAPOR\n" + "=" * 72)
        print(sonuc["rapor"])
        degerlendirmeyi_yazdir(sonuc["degerlendirme"])
    finally:
        maliyet_tablosu()
