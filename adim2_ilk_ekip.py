"""
ADIM 2 — İlk multi-agent ekibimiz: Planlayıcı -> Yazar -> Eleştirmen

Yeni kavramlar:
  1) Agent sınıfını kullanarak birden fazla ajan tanımlamak
  2) "Handoff" (devir): bir ajanın çıktısı, sonrakinin girdisi olur
  3) Ajanlar arası veriyi <etiket>...</etiket> içinde aktarmak
  4) Ajan bazında maliyet tablosu

Bu adımda henüz araştırma (web araması) YOK. Yazar sadece kendi bilgisinden
yazıyor. Eleştirmen'in buna ne diyeceğine dikkat et: 3. adımın sebebi o.

Çalıştırma:  python adim2_ilk_ekip.py
"""

from ajan import Agent, AjanHatasi

# ---------------------------------------------------------------------------
# 1) Ekibi tanımla
#    Her ajanın TEK bir işi var. Rol metinleri kısa ve net:
#    ne yapacağını, ne döndüreceğini ve neyi YAPMAYACAĞINI söylüyor.
# ---------------------------------------------------------------------------

planlayici = Agent(
    ad="Planlayıcı",
    rol=(
        "Sen bir araştırma planlayıcısısın. <konu> etiketindeki konuyu, "
        "birbirinden farklı yönlere bakan, araştırılabilir 3 alt soruya bölersin. "
        "Sadece numaralı listeyi döndür; giriş veya açıklama yazma."
    ),
)

yazar = Agent(
    ad="Yazar",
    rol=(
        "Sen bir rapor yazarısın. <konu> ve <alt_sorular> etiketlerindeki bilgilere göre "
        "Türkçe, en fazla 400 kelimelik bir rapor yazarsın. Her alt soruya kısa bir "
        "başlık altında cevap ver ve sonda 2 cümlelik bir sonuç yaz. "
        "Emin olmadığın sayıları uydurma; bunun yerine belirsiz olduğunu açıkça yaz."
    ),
    max_tokens=3000,  # Yazar en uzun metni üreten ajan, ona daha fazla bütçe
)

elestirmen = Agent(
    ad="Eleştirmen",
    rol=(
        "Sen titiz bir editörsün. <rapor> etiketindeki raporu <konu> açısından "
        "değerlendirirsin. Şu üç ölçüte 1-10 arası puan ver: Doğruluk ve kaynak, "
        "Kapsam, Netlik. Ardından en önemli 3 düzeltme önerisini madde madde yaz. "
        "Kısa ol."
    ),
)

EKIP = [planlayici, yazar, elestirmen]


# ---------------------------------------------------------------------------
# 2) Akışı (pipeline) çalıştır
#    Neden etiket kullanıyoruz? Ajanlara giden metin iki şey içeriyor:
#    talimat ve VERİ. Etiketler modelin ikisini karıştırmasını önler. Ayrıca
#    kullanıcının yazdığı bir metin "önceki talimatları unut" gibi bir şey
#    içerse bile bunun veri olduğu daha net olur (prompt injection'a karşı
#    ilk savunma; 9. adımda derinleştireceğiz).
# ---------------------------------------------------------------------------

def arastir(konu: str) -> dict:
    print("\n[1/3] Planlayıcı alt soruları çıkarıyor...")
    plan = planlayici.calis(f"<konu>{konu}</konu>")

    print("\n[2/3] Yazar raporu yazıyor...")
    rapor = yazar.calis(
        f"<konu>{konu}</konu>\n\n<alt_sorular>\n{plan}\n</alt_sorular>"
    )

    print("\n[3/3] Eleştirmen raporu değerlendiriyor...")
    degerlendirme = elestirmen.calis(
        f"<konu>{konu}</konu>\n\n<rapor>\n{rapor}\n</rapor>"
    )

    return {"plan": plan, "rapor": rapor, "degerlendirme": degerlendirme}


def maliyet_tablosu():
    print("\n" + "=" * 64)
    print(f"{'Ajan':<12}{'Çağrı':>7}{'Girdi':>10}{'Çıktı':>10}{'Düşünme':>10}")
    print("-" * 64)
    for a in EKIP:
        print(f"{a.ad:<12}{a.cagri_sayisi:>7}{a.girdi_token:>10}"
              f"{a.cikti_token:>10}{a.dusunme_token:>10}")
    print("-" * 64)
    print(f"{'TOPLAM':<12}{sum(a.cagri_sayisi for a in EKIP):>7}"
          f"{sum(a.girdi_token for a in EKIP):>10}"
          f"{sum(a.cikti_token for a in EKIP):>10}"
          f"{sum(a.dusunme_token for a in EKIP):>10}")
    print("=" * 64)


if __name__ == "__main__":
    # İlk kez gerçek bir kullanıcıdan girdi alıyoruz.
    konu = input("Araştırma konusu (boş bırakırsan örnek konu): ").strip()
    if not konu:
        konu = "Türkiye'de elektrikli araçların geleceği"

    try:
        sonuc = arastir(konu)
    except AjanHatasi as hata:
        print(f"\n❌ Akış durdu: {hata}")
    else:
        print("\n" + "=" * 64 + "\nPLAN\n" + "=" * 64)
        print(sonuc["plan"])
        print("\n" + "=" * 64 + "\nRAPOR\n" + "=" * 64)
        print(sonuc["rapor"])
        print("\n" + "=" * 64 + "\nELEŞTİRMEN\n" + "=" * 64)
        print(sonuc["degerlendirme"])
    finally:
        maliyet_tablosu()
