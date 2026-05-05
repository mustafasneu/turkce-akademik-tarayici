# Karma Kaynak Workflow (Tezara + DergiPark Birleştirme)

Bu şablon, hem Tezara tezlerini hem DergiPark makalelerini birlikte
arayıp tek bir konsolide veri seti üretmek için kullanılır.

## Ne Zaman Kullanılır

- **Bibliometric çalışmalar:** Bir alanın hem akademik hem tez
  literatürü
- **Doçentlik dosyası:** Bir konunun hem tez hem makale evrimi
- **Sistematik tarama:** PRISMA + tez hibrit yaklaşımı
- **Dijital insanlık:** Bir konunun Türk akademisindeki tüm yansımaları

## Karma Kaynak Avantajı

| Özellik | Sadece Tezara | Sadece DergiPark | Karma |
|---|---|---|---|
| Doktora/Yüksek Lisans tezleri | ✅ | ❌ | ✅ |
| Hakemli makaleler | ❌ | ✅ | ✅ |
| Atıf ağı | ❌ | ✅ | ✅ |
| DOI'li atıflar | ❌ | ✅ | ✅ |
| Yazar geçişi (tez → makale) | ❌ | ❌ | ✅ |
| Konu evrimi | Sınırlı | Sınırlı | Tam |

## Adımlar

### Adım 1: Tek arama protokolü, iki kaynak

```python
from tezara import TezaraSearch, TezaraSearchFilters
from dergipark import DergiParkSearch, DergiParkSearchFilters
from shared import AuditLogger

konu = "yapay zeka eğitim"
yil_min, yil_max = 2019, 2024

with AuditLogger("./output/karma") as audit:
    # Tezara
    tezara_filters = TezaraSearchFilters(
        q=konu,
        thesis_types=["Doktora", "Yüksek Lisans"],
        year_min=yil_min,
        year_max=yil_max,
    )
    tezler = list(TezaraSearch().search_all(tezara_filters, max_results=300))

    # DergiPark
    dp_filters = DergiParkSearchFilters(
        q=konu,
        year_min=yil_min,
        year_max=yil_max,
    )
    makaleler = list(DergiParkSearch().search_all(dp_filters, max_results=300))

print(f"Tezler: {len(tezler)}")
print(f"Makaleler: {len(makaleler)}")
print(f"TOPLAM: {len(tezler) + len(makaleler)}")
```

### Adım 2: Karma kaynak tekrar tespiti

Bu en önemli adım. Bir araştırmacı doktorasını bitirdikten sonra
makalelerini yayınlar — aynı içerik **iki ayrı kayıt** olarak görünür.
Skill bunu **flag'ler ama silmez** (her ikisi de değerli farklı
çıktılardır):

```python
from shared.deduplication import deduplicate

karma = tezler + makaleler
unique, report = deduplicate(karma, flag_cross_source=True)

print(f"Karma kaynak ilişki (tez ↔ makale): {report.cross_source_links}")

# Bu ilişkileri raporla
for grup in report.groups:
    if grup.match_reason == "cross_source_link":
        print(f"\n[FLAG] Muhtemel tez ↔ makale ilişkisi:")
        print(f"  Kanonik: {grup.canonical_source} / {grup.canonical_id}")
        for d in grup.duplicates:
            print(f"  İlişkili: {d}")
```

**Not:** Bu flag'ler raporlandığı için, kullanıcı manuel olarak hangi
kaydı tutacağına karar verir. Çoğu zaman **her ikisini de tutmak**
doğrudur (tez tam çalışmadır, makale özetlenmiş halidir).

### Adım 3: Tek bir konsolide DataFrame

```python
import pandas as pd

records = []

for r in tezler:
    records.append({
        "kaynak": "Tezara",
        "tip": "Tez",
        "alt_tip": r.tez_turu,
        "id": r.tez_no,
        "yazar": r.yazar,
        "baslik_tr": r.baslik_tr,
        "baslik_en": r.baslik_en,
        "yil": r.yil,
        "kurum": r.universite,
        "abd": r.ana_bilim_dali,
        "danisman": "; ".join(r.danismanlar) if r.danismanlar else None,
        "konular": "; ".join(r.konular) if r.konular else None,
        "doi": None,  # tezlerde yok
        "url": r.source_url,
    })

for r in makaleler:
    records.append({
        "kaynak": "DergiPark",
        "tip": "Makale",
        "alt_tip": r.article_type,
        "id": f"{r.journal_slug}/{r.article_id}",
        "yazar": "; ".join(r.authors) if r.authors else None,
        "baslik_tr": r.title,  # search'te tek başlık var
        "baslik_en": None,  # detay fetch'te gelir
        "yil": r.publication_year,
        "kurum": r.journal_title,  # makale için "kurum" = dergi
        "abd": None,
        "danisman": None,
        "konular": None,
        "doi": r.doi,
        "url": r.source_url,
    })

df = pd.DataFrame(records)
df = df.sort_values(["yil", "yazar"], ascending=[False, True])
df.to_excel("./output/karma/konsolide.xlsx", index=False)
```

### Adım 4: Konsolide bibliometric istatistikler

```python
# Yıllara göre dağılım (kaynak kırılımı ile)
print("\n=== Yıllara Göre Dağılım ===")
print(pd.crosstab(df["yil"], df["kaynak"]))

# En çok yayın yapan kurum (tez + makale dergisi)
print("\n=== En Aktif Kurum / Dergi ===")
print(df["kurum"].value_counts().head(10))

# Tip dağılımı
print("\n=== Tip Dağılımı ===")
print(df.groupby(["kaynak", "alt_tip"]).size())
```

### Adım 5: Karma atıf listesi

```python
from tezara import TezaraThesisDetail
from dergipark import DergiParkArticle, DergiParkCitationFetcher
from shared.citation_export import export_apa7_list

# Tezara için detay + atıf
thesis_detail = TezaraThesisDetail()
thesis_metadatas = []
for r in tezler:
    meta, _ = thesis_detail.fetch(r.tez_no)
    if meta:
        thesis_metadatas.append(meta)

# Tezara APA7
export_apa7_list(thesis_metadatas, "./output/karma/tezler_apa7.txt")

# DergiPark için resmi BibTeX
fetcher = DergiParkCitationFetcher()
fetcher.fetch_batch_bibtex(
    [r.article_id for r in makaleler],
    "./output/karma/makaleler.bib",
)
```

### Adım 6: Karma kaynak ilişki raporu

Cross-source flag'lerini ayrı bir Excel olarak çıkar:

```python
cross_records = []
for grup in report.groups:
    if grup.match_reason == "cross_source_link":
        cross_records.append({
            "kanonik_kaynak": grup.canonical_source,
            "kanonik_id": grup.canonical_id,
            "ilgili_kayit": grup.duplicates[0] if grup.duplicates else None,
            "guven_skoru": grup.confidence,
        })

if cross_records:
    pd.DataFrame(cross_records).to_excel(
        "./output/karma/karma_iliskiler.xlsx", index=False
    )
    print(f"\n{len(cross_records)} muhtemel karma ilişki kaydedildi.")
```

## Karma Kaynak Senaryoları

### Senaryo A: Sizin doçentlik dosyanız

Kendi yayın geçmişinizi konsolide bir görünümde sunmak için:

```python
yazar_ad = "Mustafa Sönmez"  # kendi adınız

# Tezara: kendi tezleriniz (varsa)
tezler = list(TezaraSearch().search_all(
    TezaraSearchFilters(q=yazar_ad)
))

# DergiPark: yazar adıyla
makaleler = list(DergiParkSearch().search_all(
    DergiParkSearchFilters(q="*", author=yazar_ad)
))
```

### Senaryo B: Bir öğrencinizin tüm üretimi

Bir doktora öğrencinizin tezi + sonradan yayınladığı makaleler:

```python
ogrenci = "Ali Veli"
tezler = list(TezaraSearch().search_all(
    TezaraSearchFilters(q=ogrenci, thesis_types=["Doktora"])
))
makaleler = list(DergiParkSearch().search_all(
    DergiParkSearchFilters(q="*", author=ogrenci)
))
```

### Senaryo C: Bir kurumun bibliometric analizi

```python
kurum = "Abdullah Gül Üniversitesi"

tezler = list(TezaraSearch().search_all(
    TezaraSearchFilters(q="*", universities=[kurum])
))
makaleler = list(DergiParkSearch().search_all(
    DergiParkSearchFilters(q="*", institution=kurum)
))
```

## Halüsinasyon-Sıfır Karma Çıktı

✅ Her tez kanonik Tezara URL'i içerir
✅ Her makale kanonik DergiPark URL'i içerir
✅ DOI varsa CrossRef ile doğrulanabilir
✅ Karma ilişki flag'leri **manuel inceleme için**, otomatik
   silme yok
✅ Audit log'da her fetch için SHA-256 hash
