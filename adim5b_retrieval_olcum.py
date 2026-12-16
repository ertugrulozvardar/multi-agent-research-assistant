"""
ADIM 5b — RAG'in "bulma" (retrieval) kalitesini ÖLÇMEK

Neden? 5. adımda "maliyete duyarlı karar çerçevesi nedir?" sorusunda doğru
sayfa (22) ilk 4 sonuca giremedi; yerine Öz ve Giriş gibi genel sayfalar geldi.
Bunu düzeltmeye çalışmadan önce mevcut durumu ÖLÇÜYORUZ. Aksi halde bir
değişikliğin işe yarayıp yaramadığını, ya da başka soruları bozup bozmadığını
bilemeyiz. (Bitirme projendeki ders: değerlendirme tasarımı sonucu belirler.)

Test seti: testler/retrieval_test_seti.json
  Her soru için cevabın ayrıntısının geçtiği sayfalar elle belirlendi.

Ölçütler:
  isabet@1 : Doğru sayfa 1. sırada mı?
  isabet@4 : Doğru sayfa ilk 4 sonuç içinde mi? (Araştırmacı şu an 4 sonuç görüyor)
  isabet@8 : İlk 8 içinde mi? (k'yı artırmak işe yarar mı, bunu gösterir)
  MRR      : Doğru sayfanın sırasının tersinin ortalaması (1. sıra=1, 2.=0,5, 4.=0,25,
             8'de yoksa 0). Tek bir sayıyla "doğru cevap ne kadar yukarıda?" sorusu.

LLM kullanmaz, ücretsizdir. İstediğin kadar çalıştırabilirsin.

Çalıştırma:  python adim5b_retrieval_olcum.py baseline
             python adim5b_retrieval_olcum.py v2_kelime_siniri --strateji v2
             python adim5b_retrieval_olcum.py v3_bolum_basligi --strateji v3
             (ilk kelime ölçümün etiketi; sonuç kayitlar/ altına kaydedilir
              ve önceki ölçümlerle karşılaştırılır. Yeni bir strateji ilk
              kullanıldığında doküman o stratejiyle bir kez indekslenir.)
"""

import argparse
import json
from pathlib import Path

from dokuman_deposu import STRATEJILER, VARSAYILAN_STRATEJI, DokumanDeposu

DOKUMAN_KLASORU = Path("dokumanlar")
TEST_SETI = Path("testler/retrieval_test_seti.json")
SONUC_KLASORU = Path("kayitlar/retrieval_olcumleri")
K = 8


def olc(depo: DokumanDeposu, test: dict) -> dict:
    satirlar = []
    for s in test["sorular"]:
        sonuclar = [r for r in depo.ara(s["soru"], k=K) if r["dosya"] == test["dokuman"]]
        sayfalar = [r["sayfa"] for r in sonuclar]
        # İlk doğru sonucun sırası (1'den başlar); yoksa None
        sira = next((i for i, p in enumerate(sayfalar, 1) if p in s["beklenen_sayfalar"]), None)
        satirlar.append({"id": s["id"], "soru": s["soru"], "beklenen": s["beklenen_sayfalar"],
                         "gelen": sayfalar, "sira": sira})

    n = len(satirlar)
    def isabet(k):
        return sum(1 for r in satirlar if r["sira"] and r["sira"] <= k) / n
    ozet = {
        "isabet@1": round(isabet(1), 3),
        "isabet@4": round(isabet(4), 3),
        "isabet@8": round(isabet(8), 3),
        "MRR": round(sum(1 / r["sira"] for r in satirlar if r["sira"]) / n, 3),
    }
    return {"ozet": ozet, "satirlar": satirlar}


def yazdir(sonuc: dict) -> None:
    print(f"\n{'Soru':<6}{'Beklenen':<11}{'Sıra':>6}   İlk 8 sonucun sayfaları")
    print("-" * 72)
    for r in sonuc["satirlar"]:
        sira = str(r["sira"]) if r["sira"] else "yok"
        isaret = "✅" if r["sira"] and r["sira"] <= 4 else ("🟡" if r["sira"] else "❌")
        gelen = " ".join(f"[{p}]" if p in r["beklenen"] else str(p) for p in r["gelen"])
        print(f"{r['id']:<6}{str(r['beklenen']):<11}{sira:>6} {isaret} {gelen}")
    print("-" * 72)
    print("✅ ilk 4'te   🟡 5-8 arasında   ❌ ilk 8'de yok   [köşeli] = doğru sayfa")
    o = sonuc["ozet"]
    print(f"\nisabet@1={o['isabet@1']:.0%}  isabet@4={o['isabet@4']:.0%}  "
          f"isabet@8={o['isabet@8']:.0%}  MRR={o['MRR']:.3f}")


def karsilastir(etiket: str, sonuc: dict) -> None:
    oncekiler = sorted(SONUC_KLASORU.glob("*.json"))
    if not oncekiler:
        return
    print("\nÖnceki ölçümlerle karşılaştırma:")
    print(f"  {'Etiket':<22}{'isabet@1':>10}{'isabet@4':>10}{'isabet@8':>10}{'MRR':>8}")
    for yol in oncekiler + [None]:
        if yol is not None and yol.stem == etiket:
            continue
        ad, o = (etiket + " (şimdi)", sonuc["ozet"]) if yol is None else \
                (yol.stem, json.loads(yol.read_text(encoding="utf-8"))["ozet"])
        print(f"  {ad:<22}{o['isabet@1']:>10.0%}{o['isabet@4']:>10.0%}"
              f"{o['isabet@8']:>10.0%}{o['MRR']:>8.3f}")


if __name__ == "__main__":
    ayristirici = argparse.ArgumentParser(description="Retrieval kalitesini ölçer.")
    ayristirici.add_argument("etiket", nargs="?", default="olcum",
                             help="Ölçümün adı, ör. baseline veya v3_bolum_basligi")
    ayristirici.add_argument("--strateji", default=VARSAYILAN_STRATEJI, choices=STRATEJILER,
                             help="Parçalama stratejisi (dokuman_deposu.py'deki açıklamaya bak)")
    argumanlar = ayristirici.parse_args()
    etiket = argumanlar.etiket
    test = json.loads(TEST_SETI.read_text(encoding="utf-8"))

    depo = DokumanDeposu(strateji=argumanlar.strateji)
    # Bu stratejinin koleksiyonu boşsa dokümanları bu stratejiyle indeksle
    # (zaten ekliyse atlanır)
    depo.klasoru_ekle(DOKUMAN_KLASORU)
    if depo.koleksiyon.count() == 0:
        print(f"Depo boş. '{DOKUMAN_KLASORU}' klasörüne PDF koy.")
        raise SystemExit

    print(f"📚 Depo: {depo.ozet_bilgi()}")
    print(f"🧪 Test seti: {len(test['sorular'])} soru, k={K}")
    sonuc = olc(depo, test)
    yazdir(sonuc)
    karsilastir(etiket, sonuc)

    SONUC_KLASORU.mkdir(parents=True, exist_ok=True)
    (SONUC_KLASORU / f"{etiket}.json").write_text(
        json.dumps(sonuc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n💾 Kaydedildi: {SONUC_KLASORU / (etiket + '.json')}")
