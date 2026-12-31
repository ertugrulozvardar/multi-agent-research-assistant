"""
dokuman_deposu.py — ADIM 5: RAG (Retrieval-Augmented Generation) altyapısı

RAG = modele cevap üretmeden önce İLGİLİ BİLGİYİ BULUP vermek.
Modelin eğitim bilgisi kullanıcının özel dokümanlarını (tezi, şirket raporu...)
içermez. Dokümanın tamamını her seferinde modele vermek de pahalıdır ve
çoğu zaman bağlam penceresine sığmaz. Çözüm:

  HAZIRLIK (bir kez):
    PDF -> metin -> parçalara böl (chunking) -> her parçayı vektöre çevir
    (embedding) -> vektör veritabanına kaydet

  SORGU (her soruda):
    soru -> vektöre çevir -> veritabanında EN YAKIN parçaları bul -> modele ver

Embedding nedir? Bir metni, ANLAMINI temsil eden bir sayı listesine (vektör)
çevirmek. Anlamca yakın metinlerin vektörleri de birbirine yakın olur.
"kalite tahmini" ile "hatalı ürün öngörüsü" kelime olarak hiç örtüşmez ama
vektörleri yakındır. Anahtar kelime aramasından farkı budur.

Bu dosyada iki seçim yaptık:
  - Model: intfloat/multilingual-e5-small. Ücretsiz, bilgisayarında çalışır,
    Türkçe dahil 100'den fazla dili anlar. İlk kullanımda bir kez indirilir.
  - Veritabanı: ChromaDB. Sunucu kurmadan, kayitlar/vektor_db klasöründe çalışır.
"""

import hashlib
import re
from pathlib import Path
from typing import Callable

import chromadb
from pypdf import PdfReader

MODEL_ADI = "intfloat/multilingual-e5-small"
DB_KLASORU = "kayitlar/vektor_db"

# Parça boyutu (karakter). Neden ~1000?
#  - Çok küçük parça: bir fikir ikiye bölünür, bağlam kaybolur.
#  - Çok büyük parça: alakasız metin de gelir; ayrıca bu model en fazla
#    512 token okur, fazlasını sessizce keser (yine sessiz bir hata!).
# Türkçe'de ~1000 karakter ≈ 250-350 token, sınırın rahatça altında.
PARCA_BOYUTU = 1000
# Örtüşme: Sınırda bölünen bir cümle iki parçada da bulunsun diye
# her parça bir öncekinin sonundan 200 karakter tekrar alır.
ORTUSME = 200


def parcala(metin: str, boyut: int = PARCA_BOYUTU, ortusme: int = ORTUSME,
            kelime_siniri: bool = False) -> list[str]:
    """Metni örtüşen parçalara böler; mümkünse cümle sonunda keser.

    kelime_siniri=False (v1): Örtüşme, karakter sayısına göre başlar; parça
        kelimenin ortasından başlayabilir ("se karardır ...").
    kelime_siniri=True (v2+): Parça bir cümle başından, olmazsa bir kelime
        başından başlar; cümle sonu bulunamazsa kelime sonunda biter.
    """
    metin = re.sub(r"\s+", " ", metin).strip()
    parcalar, bas = [], 0
    while bas < len(metin):
        son = min(bas + boyut, len(metin))
        if son < len(metin):
            # Kesimi parçanın ikinci yarısındaki son cümle sonuna çek
            nokta = metin.rfind(". ", bas + boyut // 2, son)
            if nokta != -1:
                son = nokta + 1
            elif kelime_siniri:
                bosluk = metin.rfind(" ", bas + boyut // 2, son)
                if bosluk != -1:
                    son = bosluk
        parca = metin[bas:son].strip()
        if parca:
            parcalar.append(parca)
        if son >= len(metin):
            break
        yeni_bas = max(son - ortusme, bas + 1)
        if kelime_siniri:
            # Örtüşme bölgesindeki ilk cümle başına, yoksa ilk kelime başına kaydır
            nokta = metin.find(". ", yeni_bas, son)
            bosluk = metin.find(" ", yeni_bas, son)
            if nokta != -1:
                yeni_bas = nokta + 2
            elif bosluk != -1:
                yeni_bas = bosluk + 1
        bas = max(yeni_bas, bas + 1)
    return parcalar


# ---------------------------------------------------------------------------
# v3: Bölüm başlıkları (contextual chunk headers)
# ---------------------------------------------------------------------------
# Bir parçayı tek başına okuyunca hangi bölümden geldiği belli olmaz:
# "Bu durumda birim başına beklenen maliyet..." cümlesi, "2.8. Maliyet Duyarlı
# Karar Modeli" başlığı olmadan "karar çerçevesi" sorusuyla zayıf eşleşir.
# Çözüm: Her parçayı, ait olduğu bölüm başlığıyla birlikte kodlamak.
# Başlıkları numaralı ve BÜYÜK HARFLİ satırlardan tanıyoruz. Bu bir sezgisel
# (heuristic) kural: tez, rapor gibi düzenli dokümanlarda çalışır; başlığı
# olmayan dokümanlarda başlık boş kalır ve sistem v2 gibi davranır.
BASLIK_DESENI = re.compile(
    r"^(BÖLÜM\s+\d+\..*|\d+(?:\.\d+)+\.\s+\S.*|GİRİŞ|SONUÇ|KAYNAKÇA|ÖZ|ABSTRACT|İÇİNDEKİLER)$"
)


def _baslik_mi(satir: str) -> bool:
    s = satir.strip()
    return (3 <= len(s) <= 110 and "...." not in s
            and bool(BASLIK_DESENI.match(s)) and s.upper() == s)


def tr_kucuk_harf(metin: str) -> str:
    # Python'un lower() fonksiyonu Türkçe "I" ve "İ" harflerini yanlış çevirir
    return metin.replace("I", "ı").replace("İ", "i").lower()


def bolumlere_ayir(sayfa_metinleri: list[str]) -> list[tuple[int, str, str]]:
    """Sayfaları (sayfa_no, bölüm_başlığı, metin) parçalarına ayırır.
    Başlık sayfalar arasında taşınır: 3. sayfada başlayan bölüm 4. sayfada da sürer."""
    bolumler, baslik = [], ""
    for sayfa_no, metin in enumerate(sayfa_metinleri, 1):
        tampon: list[str] = []
        for satir in metin.split("\n"):
            if _baslik_mi(satir):
                if tampon:
                    bolumler.append((sayfa_no, baslik, " ".join(tampon)))
                baslik, tampon = satir.strip(), [satir.strip()]
            else:
                tampon.append(satir)
        if tampon:
            bolumler.append((sayfa_no, baslik, " ".join(tampon)))
    return bolumler


def _yerel_embedding() -> Callable[[list[str]], list[list[float]]]:
    """Yerel embedding modelini yükler (ilk seferde indirir)."""
    from sentence_transformers import SentenceTransformer

    print(f"   🧠 Embedding modeli yükleniyor: {MODEL_ADI} (ilk seferde indirilir)")
    model = SentenceTransformer(MODEL_ADI)

    def kodla(metinler: list[str]) -> list[list[float]]:
        # normalize: vektörlerin uzunluğu 1 olur, kosinüs benzerliği tutarlı çalışır
        return model.encode(metinler, normalize_embeddings=True).tolist()

    return kodla


# Parçalama stratejileri. Her biri AYRI bir koleksiyonda saklanır; böylece
# baseline'ı bozmadan sürümleri yan yana ölçebiliriz (adim5b_retrieval_olcum.py).
#   v1: sayfa sayfa, karakter sayısıyla parçala (5. adımdaki ilk sürüm)
#   v2: v1 + parçalar kelime/cümle sınırında başlar ve biter
#   v3: v2 + bölüm sınırında kes + her parçaya bölüm başlığını ekle
STRATEJILER = ("v1", "v2", "v3")
VARSAYILAN_STRATEJI = "v1"


class DokumanDeposu:
    def __init__(self, klasor: str = DB_KLASORU, embedding: Callable | None = None,
                 strateji: str = VARSAYILAN_STRATEJI):
        if strateji not in STRATEJILER:
            raise ValueError(f"Bilinmeyen strateji: {strateji}. Seçenekler: {STRATEJILER}")
        self.strateji = strateji
        self._embedding = embedding  # testte sahte fonksiyon verilebilir
        self._istemci = chromadb.PersistentClient(path=klasor)
        # cosine: vektörler arasındaki AÇIYA bakar (anlam benzerliği için standart)
        # v1, ilk sürümün koleksiyon adını koruyor (yeniden indekslemeye gerek yok)
        ad = "dokumanlar" if strateji == "v1" else f"dokumanlar_{strateji}"
        self.koleksiyon = self._istemci.get_or_create_collection(
            ad, metadata={"hnsw:space": "cosine"}
        )
        # Arama sonuçlarında GERÇEKTEN döndürülen referanslar.
        # 3. adımdaki URL doğrulamasının doküman karşılığı: model kaydettiği
        # bir kaynağı uydurduysa bununla yakalayacağız.
        self.dondurulen_referanslar: set[str] = set()

    def _kodla(self, metinler: list[str]) -> list[list[float]]:
        if self._embedding is None:
            self._embedding = _yerel_embedding()
        return self._embedding(metinler)

    # ------------------------------------------------------------------ #
    # HAZIRLIK: PDF'i parçalayıp veritabanına ekle
    # ------------------------------------------------------------------ #
    def ekle(self, pdf_yolu: str | Path) -> int:
        pdf_yolu = Path(pdf_yolu)
        icerik = pdf_yolu.read_bytes()
        ozet = hashlib.sha256(icerik).hexdigest()[:16]

        # Aynı dosya zaten eklendiyse tekrar işleme (embedding zaman alır)
        mevcut = self.koleksiyon.get(where={"ozet": ozet}, limit=1)
        if mevcut["ids"]:
            print(f"   ⏭️  {pdf_yolu.name} zaten ekli, atlanıyor.")
            return 0

        okuyucu = PdfReader(pdf_yolu)
        sayfa_metinleri = [s.extract_text() or "" for s in okuyucu.pages]

        # (sayfa_no, bölüm başlığı, parça) üçlüleri; stratejiye göre üretilir
        if self.strateji == "v3":
            uclu = [(no, baslik, p)
                    for no, baslik, metin in bolumlere_ayir(sayfa_metinleri)
                    for p in parcala(metin, kelime_siniri=True)]
        else:
            uclu = [(no, "", p)
                    for no, metin in enumerate(sayfa_metinleri, 1)
                    for p in parcala(metin, kelime_siniri=(self.strateji == "v2"))]

        kimlikler, metinler, kodlanacaklar, ustveriler = [], [], [], []
        for i, (sayfa_no, baslik, parca) in enumerate(uclu):
            kimlikler.append(f"{ozet}:{sayfa_no}:{i}")
            # Saklanan metin başlığı da içerir: Araştırmacı parçanın hangi
            # bölümden geldiğini görür.
            metinler.append(f"[{baslik}] {parca}" if baslik else parca)
            # e5 modelleri kayıt metninin başına "passage: " bekler (soruya "query: ")
            kodlanacaklar.append(
                f"passage: {tr_kucuk_harf(baslik)}. {parca}" if baslik else f"passage: {parca}")
            ustveriler.append({"dosya": pdf_yolu.name, "sayfa": sayfa_no, "ozet": ozet,
                               "baslik": baslik})

        if not metinler:
            print(f"   ⚠️  {pdf_yolu.name} içinden metin çıkarılamadı "
                  "(taranmış/görsel PDF olabilir, OCR gerekir).")
            return 0

        vektorler = self._kodla(kodlanacaklar)
        self.koleksiyon.add(ids=kimlikler, documents=metinler,
                            metadatas=ustveriler, embeddings=vektorler)
        print(f"   ✅ {pdf_yolu.name}: {len(okuyucu.pages)} sayfa -> {len(metinler)} parça "
              f"eklendi (strateji {self.strateji}).")
        return len(metinler)

    def klasoru_ekle(self, klasor: str | Path) -> None:
        pdfler = sorted(Path(klasor).glob("*.pdf"))
        if not pdfler:
            print(f"   ⚠️  {klasor} klasöründe PDF yok.")
        for pdf in pdfler:
            self.ekle(pdf)

    # ------------------------------------------------------------------ #
    # SORGU: soruya en yakın parçaları bul
    # ------------------------------------------------------------------ #
    def ara(self, sorgu: str, k: int = 4) -> list[dict]:
        if self.koleksiyon.count() == 0:
            return []
        sonuc = self.koleksiyon.query(
            query_embeddings=self._kodla([f"query: {sorgu}"]),
            n_results=min(k, self.koleksiyon.count()),
        )
        bulunanlar = []
        for metin, ust, mesafe in zip(sonuc["documents"][0], sonuc["metadatas"][0],
                                      sonuc["distances"][0]):
            ref = f"dokuman://{ust['dosya']}#sayfa={ust['sayfa']}"
            self.dondurulen_referanslar.add(ref)
            bulunanlar.append({
                "referans": ref,
                "dosya": ust["dosya"],
                "sayfa": ust["sayfa"],
                # cosine mesafesi 0 (aynı) .. 2 (zıt); benzerlik = 1 - mesafe
                "benzerlik": round(1 - mesafe, 3),
                "metin": metin,
            })
        return bulunanlar

    def dosyalar(self) -> list[str]:
        kayitlar = self.koleksiyon.get(include=["metadatas"])
        return sorted({m["dosya"] for m in kayitlar["metadatas"]})

    def referans_dondu_mu(self, ref: str) -> bool:
        return ref.strip() in self.dondurulen_referanslar

    def ozet_bilgi(self) -> str:
        kayitlar = self.koleksiyon.get(include=["metadatas"])
        dosyalar = sorted({m["dosya"] for m in kayitlar["metadatas"]})
        return (f"strateji {self.strateji}, {len(kayitlar['ids'])} parça, {len(dosyalar)} dosya: "
                f"{', '.join(dosyalar) or '-'}")


def dokumani_kaldir(dosya_adi: str, klasor: str = DB_KLASORU) -> int:
    """Bir dosyanın parçalarını TÜM strateji koleksiyonlarından siler.

    Neden hepsinden? Ölçüm programı v1/v2/v3 koleksiyonlarını ayrı ayrı kullanıyor.
    Eski bir sürüm birinde kalırsa, aramada yeni sürümle yarışır ve sonuçları bozar.
    """
    istemci = chromadb.PersistentClient(path=klasor)
    silinen = 0
    for strateji in STRATEJILER:
        ad = "dokumanlar" if strateji == "v1" else f"dokumanlar_{strateji}"
        try:
            koleksiyon = istemci.get_collection(ad)
        except Exception:
            continue  # bu strateji hiç kullanılmamış
        mevcut = koleksiyon.get(where={"dosya": dosya_adi})
        if mevcut["ids"]:
            koleksiyon.delete(ids=mevcut["ids"])
            silinen += len(mevcut["ids"])
    return silinen
