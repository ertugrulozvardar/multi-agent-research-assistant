"""
ADIM 5 — Agentic RAG: Araştırmacı kullanıcının kendi dokümanlarında da arar

Hazırlık: Araştırılacak PDF'leri proje klasöründeki "dokumanlar" klasörüne koy.

Üç mod var:
  1) Sadece doküman araması: LLM YOK, ücretsiz. RAG'in "bulma" (retrieval)
     kısmını tek başına görürsün: hangi parçalar, hangi benzerlik puanıyla geliyor?
  2) Sadece dokümanlarla rapor: web araması yok, sadece token maliyeti (birkaç cent).
  3) Web + doküman ile rapor: Araştırmacı önce dokümanlara bakar, yetmezse web'e çıkar.

Neden "agentic" RAG? Klasik RAG'de kod her soruda körlemesine arama yapar
ve sonuçları modele yapıştırır. Burada ise arama bir ARAÇ: ajan ne zaman,
hangi sorguyla arayacağına ve sonucun yeterli olup olmadığına KENDİSİ karar verir.

Çalıştırma:  python adim5_rag.py
"""

import json
from pathlib import Path

from adim4_yapilandirilmis import (
    Degerlendirme, Plan, degerlendirmeyi_yazdir, elestirmen, notlari_metne_cevir,
    planlayici, yazar,
)
from ajan import Agent, AjanHatasi, Arac, web_arama_araci
from dokuman_deposu import DokumanDeposu

DOKUMAN_KLASORU = Path("dokumanlar")
RAPOR_DOSYASI = Path("kayitlar/son_rapor_rag.json")

depo = DokumanDeposu()


# ---------------------------------------------------------------------------
# 1) Araçlar
# ---------------------------------------------------------------------------

class KaynakDefteri:
    def __init__(self):
        self.notlar: list[dict] = []

    def kaydet(self, baslik: str, url: str, bulgu: str) -> str:
        # Artık iki tür kaynak var: web adresi veya doküman referansı
        if not (url.startswith("http") or url.startswith("dokuman://")):
            raise ValueError("url bir web adresi (http...) veya doküman referansı "
                             "(dokuman://...) olmalı; arama sonucundakini aynen yaz.")
        if len(bulgu) < 20:
            raise ValueError("bulgu çok kısa, en az bir tam cümle yaz.")
        no = len(self.notlar) + 1
        self.notlar.append({"no": no, "baslik": baslik, "url": url, "bulgu": bulgu})
        return f"Kaydedildi: [{no}]"


defter = KaynakDefteri()

kaynak_kaydet = Arac(
    ad="kaynak_kaydet",
    aciklama=(
        "Bulduğun önemli BİR bilgiyi kaynağıyla birlikte kaydeder. Her bulgu için ayrı "
        "çağır. Web kaynağında url'ye sayfanın tam adresini, doküman kaynağında arama "
        "sonucundaki referansı (dokuman://dosya.pdf#sayfa=N) AYNEN yaz; asla uydurma."
    ),
    parametreler={
        "type": "object",
        "properties": {
            "baslik": {"type": "string", "description": "Kaynağın başlığı veya doküman adı"},
            "url": {"type": "string", "description": "Web adresi veya dokuman:// referansı"},
            "bulgu": {"type": "string",
                      "description": "Kaynaktan öğrenilen bilgi; 1-2 cümle, kaynakta yazanın "
                                     "dışına çıkmadan, kendi cümlelerinle."},
        },
        "required": ["baslik", "url", "bulgu"],
    },
    fonksiyon=defter.kaydet,
)


def _dokumanlarda_ara(sorgu: str) -> str:
    sonuclar = depo.ara(sorgu, k=4)
    if not sonuclar:
        return "Dokümanlarda sonuç bulunamadı."
    # Sonuçları etiketli veriyle döndürüyoruz: model talimatla veriyi karıştırmasın
    return "\n\n".join(
        f'<sonuc referans="{s["referans"]}" benzerlik="{s["benzerlik"]}">\n{s["metin"]}\n</sonuc>'
        for s in sonuclar
    )


dokumanlarda_ara = Arac(
    ad="dokumanlarda_ara",
    aciklama=(
        "Kullanıcının yüklediği dokümanlarda (PDF) ANLAMSAL arama yapar; soruya en yakın 4 "
        "metin parçasını referansı ve benzerlik puanıyla döndürür. Sorguyu dokümanın dilinde, "
        "kısa ve anahtar kavramlarla yaz. Soruyla alakasız parçaları kullanma; gerekirse "
        "farklı kelimelerle tekrar ara."
    ),
    parametreler={
        "type": "object",
        "properties": {"sorgu": {"type": "string", "description": "Arama sorgusu"}},
        "required": ["sorgu"],
    },
    fonksiyon=_dokumanlarda_ara,
)


def arastirmaci_olustur(web: bool) -> Agent:
    web_talimati = (
        "Dokümanlar soruyu yeterince cevaplamıyorsa web'de ara (en fazla 2 arama). "
        if web else
        "Web araması yapamazsın; sadece dokümanları kullan. Dokümanlarda cevap yoksa "
        "bunu özetinde açıkça söyle, bilgi uydurma. "
    )
    return Agent(
        ad="Araştırmacı",
        rol=(
            "Sen bir araştırmacısın. <alt_soru> etiketindeki soruyu cevaplarsın. ÖNCE "
            "dokumanlarda_ara aracıyla kullanıcının dokümanlarında ara (en fazla 3 arama). "
            + web_talimati +
            "Bulduğun her önemli bilgiyi kaynak_kaydet aracıyla ayrı ayrı kaydet (2-4 kayıt). "
            "Bitince 2-3 cümlelik kısa bir özet yaz."
        ),
        araclar=[dokumanlarda_ara, kaynak_kaydet],
        sunucu_araclari=[web_arama_araci(max_kullanim=2)] if web else [],
        max_tur=12,
    )


# ---------------------------------------------------------------------------
# 2) Modlar
# ---------------------------------------------------------------------------

def mod_sadece_arama():
    """LLM kullanmadan, sadece vektör araması. Ücretsiz."""
    print("\nDokümanlarda arama (çıkmak için boş bırakıp Enter).")
    while True:
        soru = input("\nSoru: ").strip()
        if not soru:
            return
        for s in depo.ara(soru, k=4):
            print(f"\n  {s['benzerlik']:.3f}  {s['dosya']} — sayfa {s['sayfa']}")
            print(f"         {s['metin'][:300]}{'...' if len(s['metin']) > 300 else ''}")


def kaynak_dogrula(not_: dict, arastirmaci: Agent) -> bool:
    if not_["url"].startswith("dokuman://"):
        return depo.referans_dondu_mu(not_["url"])
    return arastirmaci.url_goruldu_mu(not_["url"])


def mod_rapor(web: bool) -> list[Agent]:
    konu = input("\nAraştırma konusu: ").strip()
    if not konu:
        print("Konu boş olamaz.")
        return []
    arastirmaci = arastirmaci_olustur(web)
    ekip = [planlayici, arastirmaci, yazar, elestirmen]

    try:
        print("\n[1/4] Planlayıcı alt soruları çıkarıyor...")
        plan: Plan = planlayici.calis_nesne(f"<konu>{konu}</konu>")
        for i, soru in enumerate(plan.alt_sorular, 1):
            print(f"      {i}. {soru}")

        for i, soru in enumerate(plan.alt_sorular, 1):
            print(f"\n[2/4] Araştırmacı {i}/{len(plan.alt_sorular)}: {soru[:90]}")
            arastirmaci.calis(f"<konu>{konu}</konu>\n<alt_soru>{soru}</alt_soru>")

        for n in defter.notlar:
            n["dogrulandi"] = kaynak_dogrula(n, arastirmaci)
        dogrulanan = [n for n in defter.notlar if n["dogrulandi"]]
        dokumandan = sum(n["url"].startswith("dokuman://") for n in dogrulanan)
        print(f"\n   {len(defter.notlar)} not, {len(dogrulanan)} doğrulandı "
              f"({dokumandan} dokümandan, {len(dogrulanan) - dokumandan} web'den).")
        for n in defter.notlar:
            if not n["dogrulandi"]:
                print(f"   ⚠️  Doğrulanamayan kaynak çıkarıldı: [{n['no']}] {n['url']}")
        if not dogrulanan:
            raise AjanHatasi("Doğrulanmış kaynak yok; rapor yazılmayacak.")
        notlar_metni = notlari_metne_cevir(dogrulanan)

        print("\n[3/4] Yazar raporu notlardan yazıyor...")
        rapor = yazar.calis(f"<konu>{konu}</konu>\n\n<notlar>\n{notlar_metni}\n</notlar>")

        print("\n[4/4] Eleştirmen raporu notlarla karşılaştırıyor...")
        degerlendirme: Degerlendirme = elestirmen.calis_nesne(
            f"<konu>{konu}</konu>\n\n"
            "<not_bilgisi>dokuman:// ile başlayan kaynaklar kullanıcının kendi yüklediği "
            "dokümanlardır; bunları birincil kaynak say.</not_bilgisi>\n\n"
            f"<notlar>\n{notlar_metni}\n</notlar>\n\n<rapor>\n{rapor}\n</rapor>"
        )
    except AjanHatasi as hata:
        print(f"\n❌ Akış durdu: {hata}")
        return ekip

    RAPOR_DOSYASI.parent.mkdir(exist_ok=True)
    RAPOR_DOSYASI.write_text(json.dumps(
        {"konu": konu, "notlar": dogrulanan, "rapor": rapor,
         "degerlendirme": degerlendirme.model_dump()},
        ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 72 + "\nRAPOR\n" + "=" * 72)
    print(rapor)
    degerlendirmeyi_yazdir(degerlendirme)
    print(f"\n   💾 Kaydedildi: {RAPOR_DOSYASI}")
    return ekip


def maliyet_tablosu(ekip: list[Agent]):
    if not ekip:
        return
    print("\n" + "=" * 72)
    print(f"{'Ajan':<12}{'Çağrı':>7}{'Girdi':>10}{'Çıktı':>9}{'Düşünme':>9}{'Arama':>7}{'Araç':>6}")
    print("-" * 72)
    for a in ekip:
        print(f"{a.ad:<12}{a.cagri_sayisi:>7}{a.girdi_token:>10}{a.cikti_token:>9}"
              f"{a.dusunme_token:>9}{a.arama_sayisi:>7}{a.arac_cagri_sayisi:>6}")
    print("=" * 72)


if __name__ == "__main__":
    DOKUMAN_KLASORU.mkdir(exist_ok=True)
    print(f"Dokümanlar hazırlanıyor ({DOKUMAN_KLASORU}/ klasörü)...")
    depo.klasoru_ekle(DOKUMAN_KLASORU)
    print(f"   📚 Depo: {depo.ozet_bilgi()}")

    if depo.koleksiyon.count() == 0:
        print(f"\nÖnce '{DOKUMAN_KLASORU}' klasörüne en az bir PDF koy, sonra tekrar çalıştır.")
        raise SystemExit

    secim = input(
        "\n1) Sadece doküman araması (ücretsiz)\n"
        "2) Sadece dokümanlarla rapor (web araması yok)\n"
        "3) Web + doküman ile rapor\nSeçim: "
    ).strip()
    if secim == "1":
        mod_sadece_arama()
    elif secim in ("2", "3"):
        maliyet_tablosu(mod_rapor(web=(secim == "3")))
    else:
        print("Geçersiz seçim.")
