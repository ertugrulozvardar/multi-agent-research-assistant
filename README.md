# Multi-Agent Research Assistant

**Kaynaklı rapor yazan, web'de ve kullanıcının kendi PDF'lerinde araştırma yapan çok ajanlı LLM sistemi.**
*A multi-agent LLM system that researches a topic on the web and in the user's own PDFs, then writes a cited report. Built from scratch on the Anthropic Claude API, without agent frameworks.*

Agent framework kullanmadan, Python ve Anthropic Claude API ile sıfırdan kuruldu. Amaç sadece ajanları çalıştırmak değil; **ne zaman güvenilebileceklerini ölçmek.**

```mermaid
flowchart TD
    K[Kullanıcının konusu] --> P[Planlayıcı<br/>konuyu alt sorulara böler · JSON]
    P --> A[Araştırmacı<br/>ajan döngüsü]
    A <--> W[(Web araması)]
    A <--> R[(Doküman araması<br/>agentic RAG · ChromaDB)]
    A --> D{Kaynak doğrulama<br/>URL / sayfa gerçekten<br/>aramada döndü mü?}
    D -- doğrulanan notlar --> Y[Yazar<br/>sadece notlardan, her iddiaya kaynak]
    D -- uydurma kaynak --> X[elenir]
    Y --> E[Eleştirmen<br/>notlarla karşılaştırır · JSON puan]
    E --> Q{Kalite eşiği}
```

## Arayüz

```bash
streamlit run app.py
```

Tarayıcıda açılan arayüzde konu yazılır, kaynak seçilir (web, kullanıcının PDF'leri veya ikisi) ve ajanların çalışması canlı izlenir. Sonuç sekmeleri iki soruyu doğrudan cevaplar:

| Sekme | Gösterdiği |
|---|---|
| Ajan adımları | Ajanlar işi nasıl paylaşıyor: Planlayıcı'nın alt soruları, Araştırmacı'nın aramaları ve araç çağrıları |
| Kaynaklar | Her kaynağın doğrulama sonucu (✅ / ⚠️); doğrulanamayanlar Yazar'a gitmez |
| Eleştirmen | Notlarla karşılaştırmalı puanlar, sorun türleri ve kalite eşiği kararı |
| Ölçümler | Retrieval benchmark sonuçları |
| Maliyet | Ajan bazında token, arama ve tahmini maliyet |

Her çalışma `kayitlar/calismalar/` altına kaydedilir ve kenar çubuğundan API çağrısı yapmadan yeniden açılabilir.

## Ne ölçüldü?

### Retrieval benchmark (RAG'in "bulma" kalitesi)

54 sayfalık bir yüksek lisans dönem projesinden, cevabının hangi sayfada olduğu elle belirlenmiş 12 soru. Üç parçalama (chunking) stratejisi ablasyonla karşılaştırıldı ([`adim5b_retrieval_olcum.py`](adim5b_retrieval_olcum.py)):

| Strateji | Değişiklik | isabet@1 | isabet@4 | isabet@8 | MRR |
|---|---|---|---|---|---|
| v1 | Sayfa sayfa, karakter sayısıyla | 33% | 92% | 92% | 0,597 |
| v2 | Parçalar kelime/cümle sınırında | 33% | **100%** | 100% | 0,618 |
| v3 | v2 + bölüm başlığı (contextual chunk headers) | **75%** | **100%** | 100% | **0,861** |

**Bulgu:** Bölüm başlıkları, doğru sayfanın ilk sırada gelme oranını %33'ten %75'e çıkardı; arayüz bu yüzden v3 kullanıyor. Ancak dokümanın önceki sürümünde aynı değişiklik, başlığı içeriğini özetlemeyen bir bölümdeki cevabı ilk 8'in dışına itmişti. Aynı yöntemin iki doküman sürümünde farklı sonuç vermesi, 12 soruluk bir setten genelleme yapılmaması gerektiğini gösteriyor. Sıradaki adımlar: hibrit arama (BM25 + embedding) ve geliştirme sırasında görülmemiş sorulardan oluşan ayrı bir test seti.

### Ajan çalıştırmalarından gözlemler
- Bir web araştırmasında kaydedilen **13 kaynağın 13'ü** gerçek arama sonuçlarıyla doğrulandı; doğrulanamayan kaynaklar Yazar'a hiç gönderilmiyor.
- LLM-as-judge Eleştirmen, araştırma notlarını görmeden değerlendirdiğinde kaynağı gösterilmiş iddiaları "kaynaksız" saydı (doğruluk 3/10). Notlar verilince hatalı tespitler kayboldu. **Değerlendiricinin kalitesi, elindeki bağlamla sınırlı.**
- Checkpoint ile tekrar çalıştırma maliyeti ~12 centten 1 centin altına indi; efor ayarı Yazar'ın düşünme token'ını 4.578'den 318'e düşürdü.

## Mühendislik kararları

| Karar | Neden |
|---|---|
| Framework yok, sıfırdan ajan döngüsü | Mekanizmayı anlamak ve hata ayıklayabilmek |
| Her ajanın tek bir işi var | Ayrı test edilebilir, ayrı değiştirilebilir |
| Ajanlar arası veri `<etiket>` içinde | Talimat ile veri karışmaz; prompt injection'a karşı ilk katman |
| `stop_reason` izleme, fail fast, otomatik tekrar | Zincirde sessiz bir hata sonraki ajanlara yayılır |
| URL ve doküman referansı doğrulama | Model kaynak uydurabilir |
| JSON Schema + Pydantic çıktılar | Kod puanları okuyup karar verebilir |
| Agentic RAG: doküman araması bir araç | Ne zaman, hangi sorguyla aranacağına ajan karar verir |
| Ölç, sonra değiştir | Retrieval benchmark, her değişiklikten önce ve sonra |

## Proje yapısı

Proje adım adım geliştirildi; her dosya bir kavramı ekliyor.

| Dosya | Kavram |
|---|---|
| `adim1_ilk_cagri.py` | LLM çağrısı, rol, hafıza, token, `stop_reason` |
| `ajan.py` | `Agent` sınıfı, ajan döngüsü, araçlar, yapılandırılmış çıktı |
| `adim2_ilk_ekip.py` | İlk ekip ve handoff |
| `adim3_arastirmali_ekip.py` | Web araması, URL doğrulama, checkpoint |
| `adim4_yapilandirilmis.py` | JSON + Pydantic, notlarla karşılaştıran Eleştirmen |
| `dokuman_deposu.py`, `adim5_rag.py` | Agentic RAG: PDF → parça → embedding → ChromaDB |
| `adim5b_retrieval_olcum.py` | Retrieval benchmark (isabet@k, MRR), parçalama ablasyonu |
| `sistem.py` | Adımların birleşik hali: taze ajanlar, kaynak seçimi, olay kaydı, çalışma kaydı |
| `app.py` | Streamlit arayüzü |

## Çalıştırma

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # ANTHROPIC_API_KEY değerini yaz
streamlit run app.py              # arayüz
# Komut satırından: python adim4_yapilandirilmis.py (web) · python adim5_rag.py (PDF)
```

Embedding modeli (`intfloat/multilingual-e5-small`) yerel çalışır ve Türkçe dahil çok dilli metinleri destekler. Test setindeki sorular yazarın kendi dokümanına aittir; doküman repoya dahil değildir.

## Yol haritası

- [x] Ajan döngüsü, araçlar, kaynak doğrulama
- [x] Yapılandırılmış çıktı ve LLM-as-judge
- [x] Agentic RAG ve retrieval benchmark
- [ ] Hibrit arama (BM25 + embedding, Reciprocal Rank Fusion)
- [ ] Paralel araştırmacılar
- [ ] Sorun türüne göre geri yönlendiren düzeltme döngüsü
- [ ] Uçtan uca eval paketi (iddia–kaynak dayanaklılığı)
- [x] Web arayüzü (Streamlit)
- [ ] Canlıya alma (herkese açık demo linki)
