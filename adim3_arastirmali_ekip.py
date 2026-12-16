"""
ADIM 3 — Ajanlara araç vermek: Araştırmacı web'de arar ve kaynak kaydeder

Akış:  Planlayıcı -> Araştırmacı (her alt soru için) -> Yazar -> Eleştirmen

Yeni kavramlar:
  1) Tool use: ajan web'de arama yapıyor (sunucu aracı) ve bulduklarını
     kaynak_kaydet ile kaydediyor (bizim yazdığımız istemci aracı)
  2) Ajan döngüsü: ekranda 🔎 ve 🔧 satırlarını izle; model kendi kararıyla
     arıyor, okuyor, kaydediyor, gerekirse tekrar arıyor
  3) Araç çıktısını doğrulamak: modelin "kaynak" dediği URL arama
     sonuçlarında gerçekten var mı?
  4) Yazar artık sadece NOTLARDAN yazıyor ve her bilgiye [no] ile kaynak gösteriyor

Çalıştırma:  python adim3_arastirmali_ekip.py
"""

import json
import re
from pathlib import Path

from ajan import Agent, AjanHatasi, Arac, web_arama_araci

# Checkpoint (ara kayıt): pahalı araştırma aşamasının sonucu burada saklanır.
# Sonraki bir aşama çökerse aramaları (ve parayı) tekrar harcamadan devam ederiz.
KAYIT_DOSYASI = Path("kayitlar/son_arastirma.json")


# ---------------------------------------------------------------------------
# 1) Paylaşılan not defteri ve istemci aracı
#    Araştırmacının bulduklarını serbest metin olarak değil, YAPILANDIRILMIŞ
#    (başlık, url, bulgu) olarak topluyoruz. Böylece kaynakları sayabilir,
#    doğrulayabilir ve Yazar'a düzenli şekilde aktarabiliriz.
# ---------------------------------------------------------------------------

class KaynakDefteri:
    def __init__(self):
        self.notlar: list[dict] = []

    def kaydet(self, baslik: str, url: str, bulgu: str) -> str:
        # Araç içinde basit kontroller: hatalı girdi gelirse modele geri bildirilir
        # ve model düzeltip tekrar dener (ajan.py -> _araci_calistir).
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
# 2) Ekip
# ---------------------------------------------------------------------------

planlayici = Agent(
    ad="Planlayıcı",
    rol=(
        "Sen bir araştırma planlayıcısısın. <konu> etiketindeki konuyu, "
        "birbirinden farklı yönlere bakan, web'de araştırılabilir 3 alt soruya bölersin. "
        "Sadece numaralı listeyi döndür; giriş veya açıklama yazma."
    ),
    efor="low",  # Basit bir iş, uzun düşünmeye gerek yok
)

arastirmaci = Agent(
    ad="Araştırmacı",
    rol=(
        "Sen bir araştırmacısın. <alt_soru> etiketindeki soruyu web'de arayarak "
        "cevaplarsın. En fazla 3 arama yap. Bulduğun her önemli bilgiyi kaynak_kaydet "
        "aracıyla ayrı ayrı kaydet (2-4 kayıt yeterli). Güncel ve güvenilir kaynakları "
        "tercih et. Kayıtları bitirince 2-3 cümlelik kısa bir özet yaz."
    ),
    araclar=[kaynak_kaydet],
    sunucu_araclari=[web_arama_araci(max_kullanim=3)],
    # max_tokens vermiyoruz -> varsayılan 8000. Araştırmacı sınıra takılıp yeniden
    # denerse aramalar da tekrarlanır (pahalı), o yüzden baştan cömert.
    max_tur=10,  # ara -> kaydet -> ara ... döngüsü için yeterli, sonsuza gitmesin
)

yazar = Agent(
    ad="Yazar",
    rol=(
        "Sen bir rapor yazarısın. <konu> hakkında Türkçe, en fazla 500 kelimelik bir rapor "
        "yazarsın. YALNIZCA <notlar> etiketindeki bilgileri kullan; notlarda olmayan "
        "bilgi, sayı veya tarih ekleme. Her bilgiden sonra kaynağını [no] şeklinde belirt. "
        "Rapor kısa başlıklı bölümlerden ve 2 cümlelik bir sonuçtan oluşsun. En sonda "
        "'Kaynaklar' başlığı altında kullandığın notları '[no] başlık - url' biçiminde listele."
    ),
    # Önceki çalıştırmada 500 kelimelik rapor için 4578 token düşündü.
    # Notlardan rapor yazmak derin akıl yürütme gerektirmiyor: eforu düşürüyoruz.
    efor="low",
)

elestirmen = Agent(
    ad="Eleştirmen",
    rol=(
        "Sen titiz bir editörsün. <rapor> etiketindeki raporu <konu> açısından "
        "değerlendirirsin. Şu üç ölçüte 1-10 arası puan ver: Doğruluk ve kaynak "
        "(her iddia [no] ile kaynaklanmış mı?), Kapsam, Netlik. Ardından en önemli "
        "3 düzeltme önerisini madde madde yaz. Kısa ol."
    ),
)

EKIP = [planlayici, arastirmaci, yazar, elestirmen]


# ---------------------------------------------------------------------------
# 3) Akış
# ---------------------------------------------------------------------------

def alt_sorulari_ayikla(plan: str) -> list[str]:
    """Planlayıcının numaralı listesini Python listesine çevirir.

    DİKKAT: Bu kırılgan bir yöntem. Model bir gün "1-" veya "Soru 1:" yazarsa
    ayıklama bozulur. 4. adımda bunu yapılandırılmış çıktı (JSON) ile çözeceğiz.
    """
    sorular = []
    for satir in plan.splitlines():
        eslesme = re.match(r"^\s*\d+[.)]\s*(.+)", satir)
        if eslesme:
            sorular.append(eslesme.group(1).strip())
    if not sorular:
        raise AjanHatasi("Planlayıcının çıktısından alt soru ayıklanamadı:\n" + plan)
    return sorular


def notlari_metne_cevir(notlar: list[dict]) -> str:
    return "\n".join(
        f"[{n['no']}] {n['baslik']} ({n['url']}): {n['bulgu']}" for n in notlar
    )


def arastirmayi_kaydet(konu: str, plan: str, notlar: list[dict]) -> None:
    KAYIT_DOSYASI.parent.mkdir(exist_ok=True)
    veri = {"konu": konu, "plan": plan, "notlar": notlar}
    KAYIT_DOSYASI.write_text(json.dumps(veri, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"   💾 Araştırma kaydedildi: {KAYIT_DOSYASI}")


def kayitli_arastirma(konu: str) -> dict | None:
    """Aynı konu için kayıtlı bir araştırma varsa döndürür."""
    if not KAYIT_DOSYASI.exists():
        return None
    veri = json.loads(KAYIT_DOSYASI.read_text(encoding="utf-8"))
    return veri if veri.get("konu") == konu else None


def arastir(konu: str) -> dict:
    kayit = kayitli_arastirma(konu)
    if kayit and input(
        f"Bu konu için kayıtlı araştırma var ({len(kayit['notlar'])} not). "
        "Aramadan tekrar kullanılsın mı? (e/h): "
    ).strip().lower() == "e":
        plan = kayit["plan"]
        defter.notlar = kayit["notlar"]
        print("   ♻️  Kayıtlı araştırma kullanılıyor, web araması yapılmayacak.")
    else:
        print("\n[1/4] Planlayıcı alt soruları çıkarıyor...")
        plan = planlayici.calis(f"<konu>{konu}</konu>")
        alt_sorular = alt_sorulari_ayikla(plan)

        for i, soru in enumerate(alt_sorular, 1):
            print(f"\n[2/4] Araştırmacı {i}/{len(alt_sorular)}: {soru[:90]}")
            arastirmaci.calis(f"<konu>{konu}</konu>\n<alt_soru>{soru}</alt_soru>")

        # Modelin verdiği her kaynağı, gerçekten gördüğü arama sonuçlarıyla karşılaştır.
        for n in defter.notlar:
            n["dogrulandi"] = arastirmaci.url_goruldu_mu(n["url"])

        # En pahalı aşama bitti: sonucu hemen diske yaz.
        arastirmayi_kaydet(konu, plan, defter.notlar)

    dogrulanan = [n for n in defter.notlar if n.get("dogrulandi")]
    print(
        f"\n   {len(defter.notlar)} not kaydedildi, "
        f"{len(dogrulanan)} tanesinin adresi arama sonuçlarında doğrulandı."
    )
    if not dogrulanan:
        raise AjanHatasi("Doğrulanmış kaynak yok; uydurma riskine karşı rapor yazılmayacak.")

    print("\n[3/4] Yazar raporu notlardan yazıyor...")
    rapor = yazar.calis(
        f"<konu>{konu}</konu>\n\n<notlar>\n{notlari_metne_cevir(dogrulanan)}\n</notlar>"
    )

    print("\n[4/4] Eleştirmen raporu değerlendiriyor...")
    degerlendirme = elestirmen.calis(
        f"<konu>{konu}</konu>\n\n<rapor>\n{rapor}\n</rapor>"
    )
    return {"plan": plan, "rapor": rapor, "degerlendirme": degerlendirme}


def notlari_yazdir():
    print("\n" + "=" * 72 + "\nNOTLAR (✅ doğrulandı / ⚠️ arama sonuçlarında yok)\n" + "=" * 72)
    for n in defter.notlar:
        isaret = "✅" if n.get("dogrulandi") else "⚠️ "
        print(f"{isaret} [{n['no']}] {n['baslik']}\n      {n['url']}\n      {n['bulgu']}")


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
        notlari_yazdir()
        print("\n" + "=" * 72 + "\nRAPOR\n" + "=" * 72)
        print(sonuc["rapor"])
        print("\n" + "=" * 72 + "\nELEŞTİRMEN\n" + "=" * 72)
        print(sonuc["degerlendirme"])
    finally:
        maliyet_tablosu()
