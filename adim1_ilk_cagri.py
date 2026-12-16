"""
ADIM 1 — Bir ajanın en küçük yapı taşı: tek bir LLM çağrısı

Bu dosyada üç şey öğreniyoruz:
  A) LLM'e nasıl soru sorulur (Messages API)
  B) "system prompt" ile modele ROL vermek  -> ajan = rol verilmiş LLM
  C) LLM'in hafızası yoktur, hafızayı BİZ tutarız -> multi-agent'ta "paylaşılan durum"un temeli

Çalıştırma:  python adim1_ilk_cagri.py
"""

import os

import anthropic
from dotenv import load_dotenv

# .env dosyasındaki değişkenleri (ANTHROPIC_API_KEY, MODEL) ortama yükler.
# Neden? Anahtarı koda yazarsak, kodu paylaştığımız anda anahtar da sızar.
load_dotenv()

MODEL = os.getenv("MODEL", "claude-haiku-5-5")

# İstemci, anahtarı ANTHROPIC_API_KEY ortam değişkeninden kendisi okur.
client = anthropic.Anthropic()


def llm_cagir(system: str, mesajlar: list[dict], max_tokens: int = 2000) -> str:
    """Tek bir LLM çağrısı yapar ve metin cevabı döndürür.

    system    : Modelin kim olduğunu / nasıl davranacağını anlatan talimat (rol).
    mesajlar  : Konuşma geçmişi. [{"role": "user"|"assistant", "content": "..."}]
    max_tokens: Cevabın en fazla kaç token olabileceği (maliyet ve süre sınırı).
    """
    yanit = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=mesajlar,
    )

    # Her çağrının maliyeti token sayısına bağlıdır. Multi-agent sistemlerde
    # çağrı sayısı katlanarak artar, o yüzden en baştan ölçmeye alışıyoruz.
    detay = getattr(yanit.usage, "output_tokens_details", None)
    dusunme = getattr(detay, "thinking_tokens", 0) if detay else 0
    print(f"   [token] girdi={yanit.usage.input_tokens}  "
          f"çıktı={yanit.usage.output_tokens} (düşünme={dusunme})  "
          f"bitiş={yanit.stop_reason}")

    # Sessiz hatayı sesli hale getir: sınıra takıldıysak uyar
    if yanit.stop_reason == "max_tokens":
        print("   ⚠️  UYARI: max_tokens sınırına takıldı, cevap eksik olabilir!")

    # Cevap "blok" listesi olarak gelir (ileride araç çağrısı blokları da gelecek).
    # Şimdilik sadece metin bloklarını birleştiriyoruz.
    return "".join(blok.text for blok in yanit.content if blok.type == "text")


def bolum_a_basit_soru():
    print("\n=== A) Basit soru ===")
    cevap = llm_cagir(
        system="Kısa ve net cevap veren bir asistansın.",
        mesajlar=[{"role": "user", "content": "Multi-agent sistem nedir? 2 cümleyle anlat."}],
    )
    print(cevap)


def bolum_b_roller():
    """Aynı konu, iki farklı rol. Model aynı; değişen tek şey system prompt.

    Multi-agent sistemlerdeki "uzman ajanlar" aslında budur: aynı (ya da farklı)
    model, farklı talimatlarla farklı işlere odaklanır. Tek bir dev prompt yerine
    işi bölmek; her parçayı daha iyi, test edilebilir ve değiştirilebilir yapar.
    """
    print("\n=== B) Aynı konu, iki farklı rol ===")
    konu = "Türkiye'de elektrikli araçların geleceği"

    planlayici_rolu = (
        "Sen bir araştırma planlayıcısısın. Sana verilen konuyu araştırılabilir "
        "3 alt soruya bölersin. Sadece numaralı liste döndür, başka bir şey yazma."
    )
    elestirmen_rolu = (
        "Sen şüpheci bir eleştirmensin. Sana verilen konuyla ilgili bir raporda "
        "en sık yapılan 3 hatayı veya önyargıyı maddeler halinde yazarsın."
    )

    print("\n-- Planlayıcı --")
    print(llm_cagir(planlayici_rolu, [{"role": "user", "content": konu}]))

    print("\n-- Eleştirmen --")
    print(llm_cagir(elestirmen_rolu, [{"role": "user", "content": konu}]))


def bolum_c_hafiza():
    """LLM API'si 'durumsuzdur' (stateless): her çağrı sıfırdan başlar.

    Model önceki çağrıyı hatırlamaz. Hatırlamasını istiyorsak geçmişi
    her seferinde 'mesajlar' listesiyle biz göndeririz. Multi-agent'ta bir ajanın
    çıktısını diğerine aktarmak da tam olarak budur: metni bir sonraki çağrının
    girdisine koymak.
    """
    print("\n=== C) Hafıza kimde? ===")
    system = "Kısa cevap ver."

    ilk_mesaj = {"role": "user", "content": "Benim adım Deniz ve elektrikli araçları araştırıyorum."}
    ilk_cevap = llm_cagir(system, [ilk_mesaj])
    print("Model:", ilk_cevap)

    soru = {"role": "user", "content": "Adım ne ve ne araştırıyorum?"}

    print("\n-- Geçmiş GÖNDERİLMEDEN --")
    print("Model:", llm_cagir(system, [soru]))

    print("\n-- Geçmiş GÖNDERİLEREK --")
    gecmis = [ilk_mesaj, {"role": "assistant", "content": ilk_cevap}, soru]
    print("Model:", llm_cagir(system, gecmis))


if __name__ == "__main__":
    print(f"Kullanılan model: {MODEL}")
    bolum_a_basit_soru()
    bolum_b_roller()
    bolum_c_hafiza()
