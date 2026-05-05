# PRISMA Sistematik Tarama Workflow

[PRISMA 2020](https://www.prisma-statement.org/) (Preferred Reporting
Items for Systematic Reviews and Meta-Analyses), sistematik literatür
taramalarında dünyada kabul gören standarttır. Bu şablon, Türkçe
akademik kaynaklarda PRISMA uyumlu bir tarama yapmak için kullanılır.

## PRISMA 4 Aşaması

```
1) IDENTIFICATION (Tanımlama)
   ↓ Kayıtların kaynak veritabanlarından toplanması
2) SCREENING (Tarama)
   ↓ Tekrar temizleme + başlık/özet eleme
3) ELIGIBILITY (Uygunluk)
   ↓ Tam metin değerlendirmesi
4) INCLUDED (Dahil Etme)
   ↓ Nihai çalışmaların listesi
```

## Adımlar

### Aşama 1: IDENTIFICATION (Tanımlama)

Her veritabanı için ayrı arama, sonuç sayısı kayıt edilir.

```python
from tezara import TezaraSearch, TezaraSearchFilters
from dergipark import DergiParkSearch, DergiParkSearchFilters
from shared import AuditLogger

# Arama protokolü
keywords = "duygu analizi"  # ya da daha karmaşık operatörlü
year_min = 2018
year_max = 2024

with AuditLogger("./output") as audit:
    # Tezara
    tezara_filters = TezaraSearchFilters(
        q=keywords,
        thesis_types=["Doktora", "Yüksek Lisans"],
        year_min=year_min,
        year_max=year_max,
    )
    tezara_results = list(TezaraSearch().search_all(tezara_filters))
    n_tezara = len(tezara_results)

    # DergiPark
    dp_filters = DergiParkSearchFilters(
        q=keywords,
        year_min=year_min,
        year_max=year_max,
    )
    dp_results = list(DergiParkSearch().search_all(dp_filters))
    n_dergipark = len(dp_results)

print(f"PRISMA Aşama 1 — IDENTIFICATION:")
print(f"  Tezara: {n_tezara} kayıt")
print(f"  DergiPark: {n_dergipark} kayıt")
print(f"  TOPLAM: {n_tezara + n_dergipark} kayıt")
```

**Raporlanması gereken:** Her veritabanı için sorgu protokolü (anahtar
kelimeler, filtreler, tarih aralığı), sonuç sayısı ve fetch tarihi.

### Aşama 2: SCREENING (Tarama)

#### 2a. Tekrar temizleme

```python
from shared.deduplication import deduplicate

combined = tezara_results + dp_results
n_before_dedup = len(combined)

unique, dedup_report = deduplicate(combined, flag_cross_source=True)
n_after_dedup = len(unique)
n_duplicates = n_before_dedup - n_after_dedup

print(f"\nPRISMA Aşama 2a — Tekrar Temizleme:")
print(f"  Birleşik: {n_before_dedup}")
print(f"  Tekrar silindi: {n_duplicates}")
print(f"  Unique: {n_after_dedup}")
print(f"  Karma kaynak (flag): {dedup_report.cross_source_links}")
```

#### 2b. Başlık/özet eleme (manuel)

Bu aşamada her kayıt iki bağımsız değerlendirici tarafından
incelenmelidir (PRISMA önerisi). Skill bu kararı veremez —
araştırmacı verir.

Önerilen iş akışı:
1. `unique` listesini Excel'e dışa aktar
2. `dahil_et`, `dahil_etme_nedeni` sütunları ekle
3. İki değerlendirici ayrı ayrı doldur
4. Anlaşmazlıklar üçüncü değerlendiriciyle çöz

```python
import pandas as pd

df = pd.DataFrame([
    {
        "kaynak": "tezara" if hasattr(r, "tez_no") else "dergipark",
        "id": r.tez_no if hasattr(r, "tez_no") else r.article_id,
        "url": r.source_url,
        "baslik_tr": getattr(r, "baslik_tr", None) or getattr(r, "title", None),
        "yil": getattr(r, "yil", None) or getattr(r, "publication_year", None),
        "yazar": getattr(r, "yazar", None) or (
            r.authors[0].full_name if hasattr(r, "authors") and r.authors else None
        ),
        "abstract_snippet": getattr(r, "abstract_snippet", None),
        "dahil_et": "",  # değerlendirici dolduracak
        "dahil_etme_nedeni": "",
    }
    for r in unique
])
df.to_excel("./output/prisma_screening.xlsx", index=False)
```

### Aşama 3: ELIGIBILITY (Uygunluk — Tam Metin)

`dahil_et=Evet` olan kayıtların **tam metnini indir**, yine
değerlendirme yap.

```python
from tezara import TezaraThesisDetail, TezaraPdfDownloader
from dergipark import DergiParkArticle, DergiParkPdfDownloader

# Excel'den dahil edilenleri oku
df_screened = pd.read_excel("./output/prisma_screening.xlsx")
included = df_screened[df_screened["dahil_et"] == "Evet"]

# Tezara PDF'leri
thesis_detail = TezaraThesisDetail()
tezara_downloader = TezaraPdfDownloader(output_dir="./output/pdfs/tezara")
n_tezara_pdf = 0
n_tezara_locked = 0

for _, row in included[included["kaynak"] == "tezara"].iterrows():
    meta, _ = thesis_detail.fetch(row["id"])
    if meta:
        result = tezara_downloader.download_from_metadata(meta)
        if result.success:
            n_tezara_pdf += 1
        elif result.erisim_durumu == "kapali":
            n_tezara_locked += 1

# DergiPark PDF'leri
article_detail = DergiParkArticle()
dp_downloader = DergiParkPdfDownloader(output_dir="./output/pdfs/dergipark")
n_dp_pdf = 0

for _, row in included[included["kaynak"] == "dergipark"].iterrows():
    # journal_slug için detay sayfasını fetch
    # (screening'de slug yoksa article_metadata'dan bulunabilir)
    pass  # Workflow'un bu kısmı projeye özel

print(f"\nPRISMA Aşama 3 — ELIGIBILITY:")
print(f"  İndirilen Tezara PDF: {n_tezara_pdf}")
print(f"  Erişime kapalı Tezara: {n_tezara_locked}")
print(f"  İndirilen DergiPark PDF: {n_dp_pdf}")
```

### Aşama 4: INCLUDED (Dahil Etme)

Tam metin değerlendirmesi sonrası nihai çalışma listesi.

```python
# Excel'de tam metin değerlendirmesi sonrası "tam_metin_dahil" sütunu
final_df = pd.read_excel("./output/prisma_eligibility.xlsx")
final_included = final_df[final_df["tam_metin_dahil"] == "Evet"]

print(f"\nPRISMA Aşama 4 — INCLUDED:")
print(f"  Nihai dahil edilen çalışma sayısı: {len(final_included)}")
```

## PRISMA 2020 Akış Diyagramı (Skill çıktıları)

```
┌─────────────────────────────────────────────────────┐
│ IDENTIFICATION                                      │
│ Tezara: {n_tezara}                                  │
│ DergiPark: {n_dergipark}                            │
│ TOPLAM: {n_total}                                   │
└─────────────────────────────────────────────────────┘
                       ↓
┌─────────────────────────────────────────────────────┐
│ SCREENING                                           │
│ Tekrar silindi: {n_duplicates}                      │
│ Başlık/özet ile elenen: {n_screened_out}            │
│ Taramaya kalan: {n_screened}                        │
└─────────────────────────────────────────────────────┘
                       ↓
┌─────────────────────────────────────────────────────┐
│ ELIGIBILITY (Tam Metin)                             │
│ Erişilen tam metin: {n_full_text}                   │
│ Tam metin değerlendirme sonrası elenen: {n_excluded}│
└─────────────────────────────────────────────────────┘
                       ↓
┌─────────────────────────────────────────────────────┐
│ INCLUDED                                            │
│ Niteleyici sentez: {n_qualitative}                  │
│ Niceliksel sentez (meta-analiz): {n_meta}           │
└─────────────────────────────────────────────────────┘
```

## Halüsinasyon-Sıfır Garantisi (PRISMA için Kritik!)

PRISMA, **şeffaflık** ve **tekrarlanabilirlik** ister. Skill bunları
sağlar:

- Her aşamada sayılar audit log'a kaydedilir
- Her kayıt kanonik kaynak URL'i içerir → reviewer doğrulayabilir
- SHA-256 hash → içerik değişikliği tespit edilebilir
- DergiPark atıfları resmi endpoint'ten → "uydurma" imkansız

## Önerilen Atıflar

PRISMA tarama metodolojinizi raporlarken şunları belirtin:
- "Tezara (https://tezara.org) ve DergiPark (https://dergipark.org.tr)
  veritabanları üzerinden Türkçe Akademik Tarayıcı (Türkçe Akademik
  Tarayıcı v1.0) skill'i ile arama yapılmıştır."
- "Tüm aramaların audit log'ları reproducibility için saklanmıştır."
- Tarih aralığı: "X tarihinde son güncellenmiştir."
