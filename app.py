"""
app.py — Multi-Agent Research Assistant arayüzü (Streamlit)

Çalıştırma:  streamlit run app.py
Tarayıcıda http://localhost:8501 adresinde açılır.

Arayüz iki şeyi görünür kılar:
  1) Ajanlar işi nasıl paylaşıyor: her adım canlı olarak listelenir.
  2) Sonucun doğruluğu nasıl kontrol ediliyor: kaynak doğrulama, Eleştirmen
     puanları ve retrieval ölçümleri ayrı sekmelerde.
"""

import pandas as pd
import streamlit as st

import sistem

st.set_page_config(page_title="Multi-Agent Research Assistant", page_icon="🔎", layout="wide")


@st.cache_resource(show_spinner="Doküman deposu ve embedding modeli yükleniyor...")
def depo_getir():
    # Embedding modeli büyük; her etkileşimde yeniden yüklenmesin diye önbellekte tutulur.
    return sistem.dokuman_deposu()


AKIS_DIYAGRAMI = """
digraph {
  rankdir=LR; node [shape=box, style="rounded,filled", fillcolor="#EEF2F8", fontname="Helvetica", fontsize=11];
  K [label="Konu", fillcolor="#FFFFFF"];
  P [label="Planlayıcı\\nalt sorular (JSON)"];
  A [label="Araştırmacı\\najan döngüsü"];
  W [label="Web araması", shape=cylinder, fillcolor="#E6F4EA"];
  R [label="Doküman araması\\n(RAG)", shape=cylinder, fillcolor="#E6F4EA"];
  D [label="Kaynak doğrulama", shape=diamond, fillcolor="#FFF4E0"];
  Y [label="Yazar\\nsadece notlardan"];
  E [label="Eleştirmen\\nnotlarla karşılaştırır"];
  K -> P -> A -> D -> Y -> E;
  A -> W [dir=both]; A -> R [dir=both];
}
"""

IKON = {"plan": "🧭", "web_arama": "🔎", "arac": "🔧", "uyari": "⚠️", "dogrulama": "🛡️"}


def guvenli(metin: str) -> str:
    """Model veya web kaynaklı metindeki Markdown/HTML işaretlerini etkisiz kılar.
    Ekranda gösterilen içerik VERİDİR; biçimlendirme komutu gibi yorumlanmamalı."""
    for k in "\\`*_[]<>#|":
        metin = metin.replace(k, "\\" + k)
    return metin

# ---------------------------------------------------------------------------
# Kenar çubuğu
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("Kaynaklar")
    web = st.toggle("Web araması", value=True, help="Güncel bilgi için. Arama başına ücretlidir.")
    dokuman = st.toggle("Dokümanlarım (RAG)", value=False,
                        help="dokumanlar/ klasöründeki PDF'lerde anlamsal arama.")

    if dokuman:
        depo = depo_getir()
        depo.klasoru_ekle(sistem.DOKUMAN_KLASORU)  # zaten ekli olanlar atlanır
        st.caption(f"📚 {depo.ozet_bilgi()}")
        with st.expander("Depodaki dokümanlar"):
            for ad in depo.dosyalar():
                st.caption(ad)
                if st.button("Depodan kaldır", key=f"kaldir_{ad}"):
                    silinen = sistem.dokuman_kaldir(ad)
                    st.toast(f"{ad} kaldırıldı ({silinen} parça).")
                    st.rerun()
        yuklenenler = st.file_uploader("PDF ekle", type="pdf", accept_multiple_files=True)
        if yuklenenler and st.button("Dokümanları depoya ekle"):
            with st.spinner("Parçalanıyor ve vektörlere çevriliyor..."):
                for f in yuklenenler:
                    sistem.pdf_ekle(depo, f.name, f.getvalue())
            st.success("Eklendi.")
            st.rerun()

    st.divider()
    st.header("Kayıtlı çalışmalar")
    kayitlar = sistem.kayitli_calismalar()
    if kayitlar:
        secim = st.selectbox("Önceki bir çalışmayı aç", kayitlar, format_func=lambda x: x[0],
                             label_visibility="collapsed")
        if st.button("Aç", width="stretch"):
            st.session_state.sonuc = sistem.calisma_yukle(secim[1])
    else:
        st.caption("Henüz kayıtlı çalışma yok.")

    st.divider()
    with st.expander("Sistem nasıl çalışıyor?"):
        st.graphviz_chart(AKIS_DIYAGRAMI)
        st.caption("Akışın sırasını kod yönetir (workflow). Araştırmacı ise hangi aracı, "
                   "hangi sorguyla kullanacağına kendisi karar veren bir ajandır.")

# ---------------------------------------------------------------------------
# Ana alan
# ---------------------------------------------------------------------------
st.title("🔎 Multi-Agent Research Assistant")
st.caption("Planlayıcı → Araştırmacı → Yazar → Eleştirmen · her kaynak rapora girmeden önce doğrulanır")

konu = st.text_input("Araştırma konusu",
                     placeholder="Örn. Üretimde kalite tahmininde değerlendirme tasarımı sonuçları nasıl etkiler?")
kaynak_yok = not (web or dokuman)
if kaynak_yok:
    st.info("Kenar çubuğundan en az bir kaynak seç.")

if st.button("Araştır", type="primary", disabled=not konu.strip() or kaynak_yok):
    with st.status("Ajanlar çalışıyor...", expanded=True) as durum:
        def olay(ajan: str, tur: str, mesaj: str, veri: dict) -> None:
            if tur == "asama":
                durum.update(label=mesaj)
                st.markdown(f"**{guvenli(mesaj)}**")
            elif tur == "cagri":
                st.caption(f"{ajan} · {mesaj}")
            else:
                st.markdown(f"{IKON.get(tur, '•')} **{ajan}** · {guvenli(mesaj)}")

        sonuc = sistem.arastir(konu.strip(), web=web, dokuman=dokuman,
                               depo=depo_getir() if dokuman else None, olay=olay)
        if sonuc["hata"]:
            durum.update(label="Akış durdu", state="error", expanded=True)
        else:
            durum.update(label=f"Tamamlandı · {sonuc['sure_sn']} sn", state="complete",
                         expanded=False)
    st.session_state.sonuc = sonuc


def sonucu_goster(s: dict) -> None:
    st.subheader(s["konu"])
    kaynak = " + ".join(k for k, a in [("Web", s["kaynaklar"]["web"]),
                                       ("Doküman", s["kaynaklar"]["dokuman"])] if a)
    st.caption(f"{s['tarih']} · Kaynak: {kaynak}")
    if s.get("hata"):
        st.error(f"Akış durdu: {s['hata']}  \nSistem eksik veya şüpheli bir sonuçla devam etmek "
                 "yerine bilerek duruyor (fail fast).")

    notlar = s.get("notlar", [])
    dogrulanan = sum(1 for n in notlar if n.get("dogrulandi"))
    d = s.get("degerlendirme")
    en_dusuk = min(d["nota_sadakat"], d["kaynak_kalitesi"], d["kapsam"], d["netlik"]) if d else None

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Doğrulanan kaynak", f"{dogrulanan}/{len(notlar)}")
    c2.metric(f"En düşük puan (eşik {sistem.KALITE_ESIGI})",
              (f"{en_dusuk}/10 {'✅' if en_dusuk >= sistem.KALITE_ESIGI else '⚠️'}") if d else "—")
    c3.metric("Süre", f"{s.get('sure_sn', '—')} sn")
    c4.metric("Tahmini maliyet", f"${s.get('tahmini_maliyet_usd', 0):.3f}")

    t_rapor, t_adim, t_kaynak, t_elestirmen, t_olcum, t_maliyet = st.tabs(
        ["📝 Rapor", "🧭 Ajan adımları", "🛡️ Kaynaklar", "🧐 Eleştirmen", "📊 Ölçümler", "💰 Maliyet"])

    with t_adim:
        st.caption("Akışın sırasını kod yönetir; Araştırmacı hangi aracı hangi sorguyla kullanacağına "
                   "kendisi karar verir. Aşağıda her ajanın sırayla yaptıkları var.")
        olaylar = [o for o in s.get("olaylar", []) if o["tur"] != "cagri"]
        if olaylar:
            for o in olaylar:
                if o["tur"] == "asama":
                    st.markdown(f"**{o['mesaj']}**")
                else:
                    st.markdown(f"`{o['zaman']} sn` {IKON.get(o['tur'], '•')} "
                                f"**{o['ajan']}** · {guvenli(o['mesaj'])}")
        else:
            st.info("Bu çalışmada adım kaydı yok.")

    with t_rapor:
        if s.get("rapor"):
            st.markdown(s["rapor"])
            st.download_button("Raporu indir (.md)", s["rapor"], file_name="rapor.md")
        else:
            st.info("Rapor yazılmadı.")

    with t_kaynak:
        if s.get("alt_sorular"):
            st.markdown("**Planlayıcının alt soruları**")
            for i, soru in enumerate(s["alt_sorular"], 1):
                st.markdown(f"{i}. {soru}")
        st.markdown("**Kaynaklar ve doğrulama**")
        st.caption("Her kaynağın adresi (veya doküman sayfası), arama aracının GERÇEKTEN döndürdüğü "
                   "sonuçlarla karşılaştırılır. ⚠️ olanlar Yazar'a hiç gönderilmez.")
        if notlar:
            st.dataframe(pd.DataFrame([{
                "No": n["no"],
                "Durum": "✅ doğrulandı" if n.get("dogrulandi") else "⚠️ elendi",
                "Tür": "Doküman" if n.get("tur") == "dokuman" else "Web",
                "Başlık": n["baslik"], "Adres": n["url"], "Bulgu": n["bulgu"],
            } for n in notlar]), hide_index=True, width="stretch")
        else:
            st.info("Kaynak kaydedilmedi.")

    with t_elestirmen:
        if d:
            st.caption("Eleştirmen raporu araştırma notlarıyla karşılaştırır ve puanları JSON olarak "
                       "verir; kod bu puanlara bakarak karar verir.")
            for ad, anahtar in [("Notlara sadakat", "nota_sadakat"), ("Kaynak kalitesi", "kaynak_kalitesi"),
                                ("Kapsam", "kapsam"), ("Netlik", "netlik")]:
                st.progress(d[anahtar] / 10, text=f"{ad}: {d[anahtar]}/10")
            if en_dusuk >= sistem.KALITE_ESIGI:
                st.success(f"Kalite kontrolünden geçti (tüm puanlar ≥ {sistem.KALITE_ESIGI}).")
            else:
                st.warning(f"Kalite kontrolünden geçemedi (en düşük puan {en_dusuk} < {sistem.KALITE_ESIGI}).")
            if d["sorunlar"]:
                st.markdown("**Bulunan sorunlar**")
                st.dataframe(pd.DataFrame([{
                    "Kaynak": f"[{x['kaynak_no']}]" if x["kaynak_no"] else "—",
                    "Tür": x["tur"], "Açıklama": x["aciklama"], "İddia": x["iddia"],
                } for x in d["sorunlar"]]), hide_index=True, width="stretch")
            if d["oneriler"]:
                st.markdown("**Öneriler**")
                for o in d["oneriler"]:
                    st.markdown(f"- {o}")
        else:
            st.info("Değerlendirme yapılmadı.")

    with t_olcum:
        st.caption("RAG'in bulma kalitesi: cevabının hangi sayfada olduğu bilinen 12 soruluk test seti. "
                   "isabet@4 = doğru sayfa ilk 4 sonuçta mı; MRR = doğru sayfa ortalamada ne kadar yukarıda.")
        olcumler = sistem.retrieval_olcumleri()
        if olcumler:
            st.dataframe(pd.DataFrame(olcumler).set_index("ölçüm"), width="stretch")
            st.caption(f"Arayüzde kullanılan strateji: {sistem.DOKUMAN_STRATEJISI} "
                       "(bu ölçümlerde her ölçütte en iyisi). v1: sayfa sayfa · v2: kelime ve "
                       "cümle sınırında parçalama · v3: v2 + bölüm başlıkları.")
        else:
            st.info("Ölçüm yok. `python adim5b_retrieval_olcum.py baseline` ile oluşturabilirsin.")

    with t_maliyet:
        if s.get("maliyet"):
            st.dataframe(pd.DataFrame(s["maliyet"]).rename(columns={
                "ajan": "Ajan", "cagri": "Çağrı", "girdi": "Girdi token", "cikti": "Çıktı token",
                "dusunme": "Düşünme token", "arama": "Web araması", "arac": "Araç çağrısı",
            }), hide_index=True, width="stretch")
            st.caption(f"Tahmini maliyet yaklaşıktır: girdi ${sistem.FIYAT_GIRDI_1M}/1M token, çıktı "
                       f"${sistem.FIYAT_CIKTI_1M}/1M token, arama ${sistem.FIYAT_ARAMA} varsayımıyla.")


if "sonuc" in st.session_state:
    st.divider()
    sonucu_goster(st.session_state.sonuc)
