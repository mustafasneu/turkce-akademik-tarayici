# Bibliometric Analiz Workflow

Bu şablon, belirli bir konu/alan üzerinde Türkiye akademik literatürünün
bibliometric analizini yapmak için kullanılır. Tezara + DergiPark + opsiyonel
CrossRef doğrulamalı, halüsinasyon-sıfır kanıt zinciriyle.

## Tipik Kullanım Senaryoları

- Bir alanın yıllara göre yayın hacmi analizi
- En çok yayın yapan üniversite/yazar tespiti
- Anahtar kelime / konu evrimi
- Atıf ağı analizi (DergiPark için)
- TÜBİTAK / SSCI başvurusu için literatür haritası
- Doçentlik dosyası için alan analizi

## Adımlar

### Adım 1: Anahtar kelime stratejisi

Konuyu tek anahtar kelime ile değil, eş anlamlı/yakın anlamlı kelime
matrisi ile aramak daha kapsamlı sonuç verir.

Örnek (iklim adaleti için):
- Birincil: "iklim adaleti"
- Eş anlamlı: "çevresel adalet", "ekolojik adalet"
- Yakın: "iklim değişikliği etiği", "çevre etiği"

### Adım 2: Tezara taraması

```python
from tezara import TezaraSearch, TezaraSearchFilters
from shared import AuditLogger

with AuditLogger("./output") as audit:
    search = TezaraSearch()

    # Birincil ve eş anlamlı her kelime için ayrı arama
    keywords = ["iklim adaleti", "çevresel adalet", "ekolojik adalet"]
    all_thesis_results = []

    for kw in keywords:
        filters = TezaraSearchFilters(
            q=kw,
            thesis_types=["Doktora", "Yüksek Lisans"],
            year_min=2010,
            year_max=2024,
        )
        results = list(search.search_all(filters, max_results=500))
        all_thesis_results.extend(results)
        audit.record_simple(
            source="tezara",
            operation="search",
            url=filters.to_url(),
            citation_id=kw,
            fetched_at=results[0].fetched_at if results else "",
            success=True,
            keyword=kw,
            count=len(results),
        )
```

### Adım 3: DergiPark taraması

```python
from dergipark import DergiParkSearch, DergiParkSearchFilters

dp_search = DergiParkSearch()
all_article_results = []

for kw in keywords:
    filters = DergiParkSearchFilters(
        q=kw,
        year_min=2010,
        year_max=2024,
    )
    results = list(dp_search.search_all(filters, max_results=500))
    all_article_results.extend(results)
```

### Adım 4: Tekrar tespiti ve temizleme

```python
from shared.deduplication import deduplicate

combined = all_thesis_results + all_article_results
unique, report = deduplicate(combined, flag_cross_source=True)

print(f"Toplam giriş: {report.total_input}")
print(f"Unique: {report.unique_count}")
print(f"Tekrar silindi: {report.duplicate_count}")
print(f"Karma kaynak ilişki (flag): {report.cross_source_links}")
```

### Adım 5: Detaylı metaveri çekimi (opsiyonel)

Liste sayfasındaki bilgiler genelde yeterli, ama atıf üretimi için tam
metaveri gerekir:

```python
from tezara import TezaraThesisDetail
from dergipark import DergiParkArticle

thesis_fetcher = TezaraThesisDetail()
thesis_metadatas = []

for r in unique:
    if hasattr(r, 'tez_no'):
        meta, _ = thesis_fetcher.fetch(r.tez_no)
        if meta:
            thesis_metadatas.append(meta)

article_fetcher = DergiParkArticle()
article_metadatas = []

for r in unique:
    if hasattr(r, 'article_id'):
        meta, _ = article_fetcher.fetch(r.journal_slug, r.article_id)
        if meta:
            article_metadatas.append(meta)
```

### Adım 6: Atıf çıktısı

```python
from shared.citation_export import export_all_formats
from dergipark import DergiParkCitationFetcher

# Tezara için: skill üretir
export_all_formats(thesis_metadatas, "./output", base_name="tezler_iklim")

# DergiPark için: resmi endpoint kullan (halüsinasyon imkansız)
fetcher = DergiParkCitationFetcher()
article_ids = [m.article_id for m in article_metadatas]
fetcher.fetch_batch_bibtex(article_ids, "./output/makaleler_iklim.bib")
fetcher.fetch_batch_ris(article_ids, "./output/makaleler_iklim.ris")
```

### Adım 7: Excel raporu (manuel)

Pandas DataFrame'e dönüştürüp Excel olarak kaydet:

```python
import pandas as pd

# Tezler
df_tez = pd.DataFrame([m.to_dict() for m in thesis_metadatas])
df_tez.to_excel("./output/tezler_iklim.xlsx", index=False, engine="openpyxl")

# Makaleler
df_makale = pd.DataFrame([m.to_dict() for m in article_metadatas])
df_makale.to_excel("./output/makaleler_iklim.xlsx", index=False, engine="openpyxl")
```

### Adım 8: Bibliometric istatistikler

Yıllara göre dağılım, üniversite/dergi dağılımı, anahtar kelime
frekansı:

```python
# Yıllara göre
print(df_tez["yil"].value_counts().sort_index())

# En çok yayın yapan üniversite
print(df_tez["universite"].value_counts().head(10))

# Anahtar kelime frekansı (Tezara)
from collections import Counter
all_kw = []
for m in thesis_metadatas:
    all_kw.extend(m.anahtar_kelimeler)
print(Counter(all_kw).most_common(20))
```

## Çıktılar

Bu workflow sonunda `./output/` klasöründe:

- `tezler_iklim.bib`, `.json`, `.ris`, `_apa7.txt`, `_chicago.txt`
- `makaleler_iklim.bib`, `.ris` (DergiPark resmi endpoint'ten)
- `tezler_iklim.xlsx`, `makaleler_iklim.xlsx`
- `provenance_<timestamp>.jsonl` (audit log — kanıt zinciri)

## Halüsinasyon-Sıfır Garantisi

- Her atıfın `source_url` alanı vardır → tıklayıp doğrulayabilirsiniz
- Audit log her fetch için SHA-256 hash içerir → içerik değişikliği
  tespit edilebilir
- DergiPark atıfları **resmi endpoint'ten** gelir, üretilmez
- Tezara atıfları sadece sayfada bulunan alanlardan üretilir, eksik
  alan boş bırakılır
