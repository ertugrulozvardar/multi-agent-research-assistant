"""
sistem.py — Adımlarda öğrendiklerimizin birleşik, tekrar kullanılabilir hali

Arayüz (app.py) bu modülü kullanır. adimN_*.py dosyaları öğrenme adımlarıydı;
bu dosya onların "ürün" sürümü:
  - Her çalıştırmada TAZE ajanlar ve not defteri oluşturulur. (Adım dosyalarında
    ajanlar modül düzeyindeydi; arayüzde art arda çalıştırınca sayaçlar ve notlar
    birbirine karışırdı.)
  - Kaynak seçimi: web, doküman veya ikisi birden.
  - Her adım bir "olay" olarak dışarı bildirilir; arayüz bunları canlı gösterir.
  - Her çalıştırma kayitlar/calismalar/ altına JSON olarak kaydedilir; görüşmede
    internet veya API sorunu olursa kayıtlı bir çalışma anında açılabilir.
"""

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from adim4_yapilandirilmis import Degerlendirme, Plan
from ajan import Agent, AjanHatasi, Arac, web_arama_araci
from dokuman_deposu import DokumanDeposu, dokumani_kaldir

CALISMA_KLASORU = Path("kayitlar/calismalar")
OLCUM_KLASORU = Path("kayitlar/retrieval_olcumleri")
DOKUMAN_KLASORU = Path("dokumanlar")

# 5b ölçümü (revize, 54 sayfalık doküman): v3 her ölçütte en iyi
# (isabet@1 %75, isabet@4 %100, MRR 0,861). Dokümanın ilk sürümünde v3 bir soruyu
# kaybettirmişti; doküman değişirse ölçüm tekrarlanıp bu seçim gözden geçirilmeli.
DOKUMAN_STRATEJISI = "v3"
KALITE_ESIGI = 7

# Yaklaşık fiyatlar (USD). Değişebilir; arayüzde "yaklaşık" olarak gösterilir.
FIYAT_GIRDI_1M = 0.10   # milyon girdi token'ı (Haiku 5.5 başlangıç fiyatı)
FIYAT_CIKTI_1M = 0.50   # milyon çıktı token'ı
FIYAT_ARAMA = 0.01      # web araması: 1.000 aramada 10 $

# olay(ajan_adi, tur, mesaj, veri)
Olay = Callable[[str, str, str, dict], None]


# ---------------------------------------------------------------------------
# Rol metinleri (adım 4 ve 5'teki rollerin birleşik hali)
# ---------------------------------------------------------------------------

PLANLAYICI_ROL = (
    "Sen bir araştırma planlayıcısısın. <konu> etiketindeki konuyu, birbirinden "
    "farklı yönlere bakan, araştırılabilir 3 alt soruya bölersin."
)

YAZAR_ROL = (
    "Sen bir rapor yazarısın. <konu> hakkında Türkçe, en fazla 500 kelimelik bir rapor "
    "yazarsın. YALNIZCA <notlar> etiketindeki bilgileri kullan; notlarda olmayan bilgi, "
    "sayı veya tarih ekleme. Her bilgiden sonra kaynağını [no] şeklinde belirt. Notta "
    "'doğrulanmalı' gibi bir çekince varsa ya bu çekinceyi rapora taşı ya da o bilgiyi "
    "kullanma. Rapor kısa başlıklı bölümlerden ve 2 cümlelik bir sonuçtan oluşsun. En "
    "sonda 'Kaynaklar' başlığı altında kullandığın notları '[no] başlık - adres' "
    "biçiminde listele."
)

ELESTIRMEN_ROL = (
    "Sen titiz bir editörsün. <rapor> etiketindeki raporu, <notlar> etiketindeki "
    "araştırma notlarıyla karşılaştırarak değerlendirirsin.\n"
    "- Raporun her iddiasını ilgili [no] notuyla karşılaştır: not bunu gerçekten söylüyor mu?\n"
    "- Kaynakların türüne bak: resmi kurum, şirket duyurusu veya makale mi, yoksa haber "
    "derleyici, blog veya satıcı anketi mi? dokuman:// ile başlayan kaynaklar kullanıcının "
    "kendi dokümanlarıdır; bunları birincil kaynak say.\n"
    "- ÖNEMLİ: Kendi bilginle notları yalanlamaya çalışma. Senin bilgin eski olabilir. "
    "Senin işin raporun notlara sadakatini ve kaynak kalitesini denetlemek."
)


def arastirmaci_rolu(web: bool, dokuman: bool) -> str:
    if web and dokuman:
        arama = ("ÖNCE dokumanlarda_ara ile kullanıcının dokümanlarında ara (en fazla 3 "
                 "arama). Dokümanlar soruyu yeterince cevaplamıyorsa web'de ara (en fazla "
                 "2 arama). ")
    elif dokuman:
        arama = ("dokumanlarda_ara ile kullanıcının dokümanlarında ara (en fazla 3 arama). "
                 "Web araması yapamazsın. Dokümanlarda cevap yoksa bunu özetinde açıkça "
                 "söyle; bilgi uydurma. ")
    else:
        arama = ("Web'de ara (en fazla 3 arama). Mümkünse birincil kaynakları (resmi kurum, "
                 "şirketin kendi duyurusu, makale) haber derleyici sitelere tercih et. ")
    return (
        "Sen bir araştırmacısın. <alt_soru> etiketindeki soruyu cevaplarsın. " + arama +
        "Bulduğun her önemli bilgiyi kaynak_kaydet aracıyla ayrı ayrı kaydet (2-4 kayıt). "
        "Bitince 2-3 cümlelik kısa bir özet yaz."
    )


# ---------------------------------------------------------------------------
# Araçlar
# ---------------------------------------------------------------------------

class KaynakDefteri:
    def __init__(self):
        self.notlar: list[dict] = []

    def kaydet(self, baslik: str, url: str, bulgu: str) -> str:
        if not (url.startswith("http") or url.startswith("dokuman://")):
            raise ValueError("url bir web adresi (http...) veya doküman referansı "
                             "(dokuman://...) olmalı; arama sonucundakini aynen yaz.")
        if len(bulgu) < 20:
            raise ValueError("bulgu çok kısa, en az bir tam cümle yaz.")
        no = len(self.notlar) + 1
        self.notlar.append({"no": no, "baslik": baslik, "url": url, "bulgu": bulgu})
        return f"Kaydedildi: [{no}]"


def kaynak_kaydet_araci(defter: KaynakDefteri) -> Arac:
    return Arac(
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
                                         "dışına çıkmadan, kendi cümlelerinle. Sayı varsa tarihiyle."},
            },
            "required": ["baslik", "url", "bulgu"],
        },
        fonksiyon=defter.kaydet,
    )


def dokuman_araci(depo: DokumanDeposu) -> Arac:
    def ara(sorgu: str) -> str:
        sonuclar = depo.ara(sorgu, k=4)
        if not sonuclar:
            return "Dokümanlarda sonuç bulunamadı."
        return "\n\n".join(
            f'<sonuc referans="{s["referans"]}" benzerlik="{s["benzerlik"]}">\n{s["metin"]}\n</sonuc>'
            for s in sonuclar
        )

    return Arac(
        ad="dokumanlarda_ara",
        aciklama=(
            "Kullanıcının yüklediği dokümanlarda (PDF) ANLAMSAL arama yapar; soruya en yakın 4 "
            "metin parçasını referansı ve benzerlik puanıyla döndürür. Sorguyu dokümanın dilinde, "
            "kısa ve anahtar kavramlarla yaz. Alakasız parçaları kullanma; gerekirse farklı "
            "kelimelerle tekrar ara."
        ),
        parametreler={
            "type": "object",
            "properties": {"sorgu": {"type": "string", "description": "Arama sorgusu"}},
            "required": ["sorgu"],
        },
        fonksiyon=ara,
    )


# ---------------------------------------------------------------------------
# Doküman deposu yardımcıları
# ---------------------------------------------------------------------------

def dokuman_deposu() -> DokumanDeposu:
    return DokumanDeposu(strateji=DOKUMAN_STRATEJISI)


def pdf_ekle(depo: DokumanDeposu, dosya_adi: str, icerik: bytes) -> int:
    """Yüklenen PDF'i dokumanlar/ klasörüne kaydeder ve depoya ekler."""
    DOKUMAN_KLASORU.mkdir(exist_ok=True)
    yol = DOKUMAN_KLASORU / Path(dosya_adi).name  # klasör dışına yazmayı engelle
    yol.write_bytes(icerik)
    return depo.ekle(yol)


def dokuman_kaldir(dosya_adi: str) -> int:
    """Dosyayı dokumanlar/ klasöründen ve depodaki tüm koleksiyonlardan kaldırır.
    Önce dosya silinir; aksi halde arayüz bir sonraki yenilemede onu yeniden eklerdi."""
    yol = DOKUMAN_KLASORU / Path(dosya_adi).name
    if yol.exists():
        yol.unlink()
    return dokumani_kaldir(Path(dosya_adi).name)


# ---------------------------------------------------------------------------
# Akış
# ---------------------------------------------------------------------------

def _sessiz(ajan: str, tur: str, mesaj: str, veri: dict) -> None:
    pass


def arastir(konu: str, web: bool = True, dokuman: bool = False,
            depo: DokumanDeposu | None = None, olay: Olay | None = None) -> dict:
    """Bir araştırmayı baştan sona çalıştırır; sonucu kaydedip döndürür.
    Hata olursa akış durur (fail fast) ve o ana kadarki sonuç hata mesajıyla döner."""
    baslangic = time.time()
    dis_olay = olay or _sessiz
    olaylar: list[dict] = []

    def olay(ajan: str, tur: str, mesaj: str, veri: dict) -> None:
        # Her adım hem arayüze iletilir hem de sonuçla birlikte kaydedilir;
        # böylece kayıtlı bir çalışma açıldığında ajan adımları da görülebilir.
        olaylar.append({"zaman": round(time.time() - baslangic, 1), "ajan": ajan,
                        "tur": tur, "mesaj": mesaj})
        dis_olay(ajan, tur, mesaj, veri)

    if not (web or dokuman):
        raise ValueError("En az bir kaynak seçilmeli: web veya doküman.")
    if dokuman and depo is None:
        raise ValueError("Doküman araması için depo verilmeli.")

    defter = KaynakDefteri()
    if depo is not None:
        depo.dondurulen_referanslar = set()  # önceki çalıştırmanın referansları sayılmasın

    araclar = [kaynak_kaydet_araci(defter)]
    if dokuman:
        araclar.insert(0, dokuman_araci(depo))
    planlayici = Agent("Planlayıcı", PLANLAYICI_ROL, efor="low", cikti_semasi=Plan, olay=olay)
    arastirmaci = Agent(
        "Araştırmacı", arastirmaci_rolu(web, dokuman), araclar=araclar,
        sunucu_araclari=[web_arama_araci(max_kullanim=2 if dokuman else 3)] if web else [],
        max_tur=12, olay=olay,
    )
    yazar = Agent("Yazar", YAZAR_ROL, efor="low", olay=olay)
    elestirmen = Agent("Eleştirmen", ELESTIRMEN_ROL, cikti_semasi=Degerlendirme, olay=olay)
    ekip = [planlayici, arastirmaci, yazar, elestirmen]

    sonuc = {
        "konu": konu,
        "tarih": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "kaynaklar": {"web": web, "dokuman": dokuman},
        "alt_sorular": [], "notlar": [], "rapor": "", "degerlendirme": None, "hata": None,
    }

    try:
        olay("Sistem", "asama", "1/4 · Planlayıcı konuyu alt sorulara bölüyor", {})
        plan: Plan = planlayici.calis_nesne(f"<konu>{konu}</konu>")
        sonuc["alt_sorular"] = plan.alt_sorular
        for i, soru in enumerate(plan.alt_sorular, 1):
            olay("Planlayıcı", "plan", f"{i}. {soru}", {"soru": soru})

        for i, soru in enumerate(plan.alt_sorular, 1):
            olay("Sistem", "asama", f"2/4 · Araştırmacı alt soru {i}/{len(plan.alt_sorular)}", {})
            arastirmaci.calis(f"<konu>{konu}</konu>\n<alt_soru>{soru}</alt_soru>")

        # Doğrulama: her kaynak, aracın GERÇEKTEN döndürdüğü sonuçlarda var mı?
        for n in defter.notlar:
            n["tur"] = "dokuman" if n["url"].startswith("dokuman://") else "web"
            n["dogrulandi"] = (depo.referans_dondu_mu(n["url"]) if n["tur"] == "dokuman"
                               else arastirmaci.url_goruldu_mu(n["url"]))
            olay("Sistem", "dogrulama",
                 f"{'✅' if n['dogrulandi'] else '⚠️'} [{n['no']}] {n['baslik']}",
                 {"no": n["no"], "dogrulandi": n["dogrulandi"]})
        sonuc["notlar"] = defter.notlar
        dogrulanan = [n for n in defter.notlar if n["dogrulandi"]]
        if not dogrulanan:
            raise AjanHatasi("Doğrulanmış kaynak yok; uydurma riskine karşı rapor yazılmadı.")
        notlar_metni = "\n".join(
            f"[{n['no']}] {n['baslik']} ({n['url']}): {n['bulgu']}" for n in dogrulanan)

        olay("Sistem", "asama", "3/4 · Yazar raporu doğrulanmış notlardan yazıyor", {})
        sonuc["rapor"] = yazar.calis(
            f"<konu>{konu}</konu>\n\n<notlar>\n{notlar_metni}\n</notlar>")

        olay("Sistem", "asama", "4/4 · Eleştirmen raporu notlarla karşılaştırıyor", {})
        d: Degerlendirme = elestirmen.calis_nesne(
            f"<konu>{konu}</konu>\n\n<notlar>\n{notlar_metni}\n</notlar>\n\n"
            f"<rapor>\n{sonuc['rapor']}\n</rapor>")
        sonuc["degerlendirme"] = d.model_dump()
    except AjanHatasi as hata:
        sonuc["hata"] = str(hata)
        olay("Sistem", "uyari", f"Akış durdu: {hata}", {})

    sonuc["maliyet"] = [
        {"ajan": a.ad, "cagri": a.cagri_sayisi, "girdi": a.girdi_token, "cikti": a.cikti_token,
         "dusunme": a.dusunme_token, "arama": a.arama_sayisi, "arac": a.arac_cagri_sayisi}
        for a in ekip
    ]
    sonuc["tahmini_maliyet_usd"] = round(
        sum(a.girdi_token for a in ekip) / 1e6 * FIYAT_GIRDI_1M
        + sum(a.cikti_token for a in ekip) / 1e6 * FIYAT_CIKTI_1M
        + sum(a.arama_sayisi for a in ekip) * FIYAT_ARAMA, 4)
    sonuc["sure_sn"] = round(time.time() - baslangic, 1)
    sonuc["olaylar"] = olaylar

    CALISMA_KLASORU.mkdir(parents=True, exist_ok=True)
    dosya = CALISMA_KLASORU / f"{datetime.now():%Y%m%d-%H%M%S-%f}.json"
    dosya.write_text(json.dumps(sonuc, ensure_ascii=False, indent=2), encoding="utf-8")
    sonuc["dosya"] = str(dosya)
    return sonuc


# ---------------------------------------------------------------------------
# Kayıtlar
# ---------------------------------------------------------------------------

def kayitli_calismalar() -> list[tuple[str, Path]]:
    """(etiket, dosya) listesi, en yeni önce."""
    if not CALISMA_KLASORU.exists():
        return []
    liste = []
    for yol in sorted(CALISMA_KLASORU.glob("*.json"), reverse=True):
        try:
            v = json.loads(yol.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        kaynak = "+".join(k for k, acik in [("web", v["kaynaklar"]["web"]),
                                            ("doküman", v["kaynaklar"]["dokuman"])] if acik)
        liste.append((f"{v['tarih']} · {kaynak} · {v['konu'][:45]}", yol))
    return liste


def calisma_yukle(yol: Path) -> dict:
    v = json.loads(Path(yol).read_text(encoding="utf-8"))
    v["dosya"] = str(yol)
    return v


def retrieval_olcumleri() -> list[dict]:
    if not OLCUM_KLASORU.exists():
        return []
    satirlar = []
    for yol in sorted(OLCUM_KLASORU.glob("*.json")):
        try:
            ozet = json.loads(yol.read_text(encoding="utf-8"))["ozet"]
        except (json.JSONDecodeError, KeyError, OSError):
            continue
        satirlar.append({"ölçüm": yol.stem, **ozet})
    return satirlar
