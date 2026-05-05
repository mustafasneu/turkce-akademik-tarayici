# TÜBİTAK 1001 Başvurusu için Atıf Hazırlama Workflow

Bu şablon, TÜBİTAK 1001 (veya 3501, 1003, ARDEB) başvuruları için
literatür incelemesi ve atıf listesi hazırlamak amacıyla kullanılır.
Halüsinasyon-sıfır prensibiyle, hakem doğrulayabilen kanıt zinciri
sağlar.

## Neden Önemli

TÜBİTAK hakem değerlendirmesinde **literatür yeterliliği** ve **atıf
doğruluğu** kritik kriterlerdir. Sahte/uydurma atıflar (LLM
halüsinasyonu) başvuruyu doğrudan reddettirebilir. Bu skill ile her
atıfın **kanonik URL'i** vardır → hakem tek tıkla doğrulayabilir.

## Senaryo

Diyelim ki TÜBİTAK 1001'e "Türkçe sosyal medya metinlerinde duygu
analizi: Plutchik 8'li model" konulu bir başvuru yapacaksınız.

## Adımlar

### Adım 1: Konu haritası çıkar

TÜBİTAK başvurularında "literatür inceleme" bölümü için **kapsamlı**
arama gerekir. Önce konuyu alt başlıklara böl:

- Genel: "duygu analizi", "sentiment analysis"
- Spesifik: "Plutchik duygular", "Plutchik emotion model"
- Türkçe NLP: "Türkçe metin sınıflandırma", "Türkçe doğal dil işleme"
- Yöntemler: "BERT Türkçe", "transformer Türkçe duygu"
- Sosyal medya: "Twitter duygu analizi", "sosyal medya metin"

### Adım 2: Tezara taraması — son tezleri bul

```python
from tezara import TezaraSearch, TezaraSearchFilters
from shared import AuditLogger

with AuditLogger("./tubitak_basvuru") as audit:
    search = TezaraSearch()

    keywords_groups = {
        "duygu_analizi": ["duygu analizi", "duygu sınıflandırma"],
        "plutchik": ["Plutchik", "8 emotion"],
        "turkce_nlp": ["Türkçe doğal dil işleme", "Türkçe metin"],
        "sosyal_medya": ["Twitter duygu", "sosyal medya analizi"],
    }

    all_thesis = {}  # tez_no -> result (deduplikasyon için)

    for category, kws in keywords_groups.items():
        for kw in kws:
            filters = TezaraSearchFilters(
                q=kw,
                thesis_types=["Doktora", "Yüksek Lisans"],
                year_min=2018,  # son 6 yıl güncel literatür
                year_max=2024,
            )
            for r in search.search_all(filters, max_results=200):
                all_thesis[r.tez_no] = r

    print(f"Tezara'da bulunan unique tez sayısı: {len(all_thesis)}")
```

### Adım 3: DergiPark taraması — Türkçe makaleler

```python
from dergipark import DergiParkSearch, DergiParkSearchFilters

dp_search = DergiParkSearch()
all_articles = {}

for category, kws in keywords_groups.items():
    for kw in kws:
        filters = DergiParkSearchFilters(q=kw, year_min=2018, year_max=2024)
        for r in dp_search.search_all(filters, max_results=200):
            key = (r.journal_slug, r.article_id)
            all_articles[key] = r

print(f"DergiPark'ta bulunan unique makale sayısı: {len(all_articles)}")
```

### Adım 4: Detay metaveri çekimi

Atıf üretmek için tam metaveri gerekir.

```python
from tezara import TezaraThesisDetail
from dergipark import DergiParkArticle

thesis_detail = TezaraThesisDetail()
thesis_metadatas = []
for tez_no in all_thesis:
    meta, _ = thesis_detail.fetch(tez_no)
    if meta:
        thesis_metadatas.append(meta)

article_detail = DergiParkArticle()
article_metadatas = []
for slug, aid in all_articles:
    meta, _ = article_detail.fetch(slug, aid)
    if meta:
        article_metadatas.append(meta)
```

### Adım 5: CrossRef ile DergiPark DOI'lerini doğrula (öneri)

TÜBİTAK başvurusu için ekstra güvenlik:

```python
from shared.crossref_verify import CrossRefVerifier

verifier = CrossRefVerifier(contact_email="sizin@email.com")
verify_results = verifier.verify_batch(article_metadatas)

# Sadece "verified" olanları kullan
verified_ids = {
    r.article_id for r in verify_results
    if r.overall_status == "verified"
}
verified_articles = [
    m for m in article_metadatas if m.article_id in verified_ids
]

print(f"CrossRef doğrulanan makale: {len(verified_articles)} / {len(article_metadatas)}")
```

### Adım 6: APA7 atıf listesi

TÜBİTAK 1001 başvuru formu APA stilini önerir. Skill Türkçe APA7 üretir:

```python
from shared.citation_export import export_apa7_list, export_bibtex
from dergipark import DergiParkCitationFetcher

# Tezara için: skill üretir (zaten kanonik URL içerir)
export_apa7_list(thesis_metadatas, "./tubitak_basvuru/tezler_apa7.txt")
export_bibtex(thesis_metadatas, "./tubitak_basvuru/tezler.bib")

# DergiPark için: resmi BibTeX endpoint
fetcher = DergiParkCitationFetcher()
fetcher.fetch_batch_bibtex(
    [m.article_id for m in verified_articles],
    "./tubitak_basvuru/makaleler.bib",
)
```

### Adım 7: Excel literatür matrisi

TÜBİTAK hakeminin gözünden bakınca, **konuya göre sınıflanmış** bir
literatür matrisi etkili sunar:

```python
import pandas as pd

# Tüm kayıtları birleştir
records = []
for m in thesis_metadatas:
    records.append({
        "tip": "Tez",
        "tur": m.tez_turu,
        "yazar": m.yazar,
        "baslik": m.baslik_tr,
        "yil": m.yil,
        "kurum": m.universite,
        "url": m.source_url,
        "anahtar_kelimeler": ", ".join(m.anahtar_kelimeler) if m.anahtar_kelimeler else "",
    })
for m in verified_articles:
    records.append({
        "tip": "Makale",
        "tur": m.article_type,
        "yazar": m.authors[0].full_name if m.authors else None,
        "baslik": m.title_tr or m.title,
        "yil": m.publication_date[:4] if m.publication_date else None,
        "kurum": m.publisher,
        "url": m.source_url,
        "anahtar_kelimeler": ", ".join(m.keywords) if m.keywords else "",
    })

df = pd.DataFrame(records).sort_values(["yil", "yazar"], ascending=[False, True])
df.to_excel("./tubitak_basvuru/literatur_matrisi.xlsx", index=False)
```

### Adım 8: Audit log → kanıt klasörü

`./tubitak_basvuru/provenance_*.jsonl` dosyasını başvuru ekiyle
**arşivleyin**. Hakem itiraz ederse:
- Her atıfın hangi tarihte fetch edildiği
- SHA-256 hash → içerik aynı mı doğrulanabilir
- Kanonik URL → tıklanır, doğrulanır

## TÜBİTAK Başvurusunda Kullanım Örneği

> **Literatür İncelemesi Bölümü**
>
> Türkçe sosyal medya metinlerinde duygu analizi, son yıllarda artan
> bir araştırma alanıdır (Yıldız ve ark., 2023). Bu alanda yayınlanan
> 47 doktora tezi (Tezara, 2024) ve 89 SCI/TR Dizin makalesi (DergiPark,
> 2024) sistematik olarak incelenmiştir. Tüm referansların kanıt
> zinciri ek dosyada (provenance_20260505.jsonl) sunulmuştur.

## Halüsinasyon-Sıfır TÜBİTAK Garantisi

✅ **Sahte yazar adı:** Yok — sadece Tezara/DergiPark'tan gelen
   isimler kullanılır
✅ **Sahte DOI:** Yok — DergiPark resmi endpoint'ten gelir, opsiyonel
   CrossRef doğrulaması var
✅ **Sahte yıl:** Yok — kanonik kaynaktan parse edilir
✅ **Sahte dergi adı:** Yok — `citation_journal_title` meta tag'inden
   gelir
✅ **Sahte tez numarası:** İmkansız — Tezara `tez_no` kanonik
✅ **Hakem doğrulanabilir:** Her atıf URL içerir, tek tıkla kontrol
   edilir

## Sıkça Yapılan Hatalar

❌ **Hata:** LLM'den "duygu analizi alanında 2022'de yayınlanmış
   önemli Türk tezleri" istemek
   → LLM halüsinasyon yapar, sahte tez no/yazar üretebilir.
✅ **Doğru:** Bu skill ile Tezara'yı tarayın, gerçek tez_no'ları alın.

❌ **Hata:** Web search snippet'lerinden atıf üretmek
   → Snippet'ler eksik/yanlış olabilir.
✅ **Doğru:** `article_metadata.fetch()` ile tam metaveri çekin.

❌ **Hata:** "Bu makale şu yazarlara aittir" diye varsayım yapmak
✅ **Doğru:** `citation_author` meta tag'lerinden gelen tam listeyi
   kullanın.
