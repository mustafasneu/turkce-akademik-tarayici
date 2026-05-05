# Türkçe Akademik Tarayıcı

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![Halucination-Free](https://img.shields.io/badge/halucination-zero-green.svg)](#hal%C3%BCsinasyon-s%C4%B1f%C4%B1r-prensibi)

Türkiye akademik kaynaklarından (**Tezara/YÖK tezleri** ve **DergiPark
makaleleri**) **halüsinasyon-sıfır** prensibiyle metaveri çekme, atıf
üretme, PDF indirme ve bibliometric analiz için Claude skill'i.

## 🎯 Niye Bu Skill?

LLM'ler akademik atıf üretirken sıkça **uydurma yazar/yıl/DOI** üretir.
TÜBİTAK, SSCI, doçentlik gibi süreçlerde bu **kabul edilemez**. Bu
skill, atıfları **sadece kanonik kaynaklardan** üretir — her atıfın
URL'si tıklanır, hakem doğrulayabilir.

## ✨ Özellikler

- 🔍 **Tezara entegrasyonu** — YÖK tezlerinin temizlenmiş arayüzü
- 📄 **DergiPark entegrasyonu** — 3000+ Türk akademik dergisi
- ✅ **Halüsinasyon-sıfır** — Her atıf kanonik URL içerir
- 📚 **5 atıf formatı** — BibTeX, CSL-JSON, RIS, APA7, Chicago
- 🔗 **DergiPark resmi BibTeX/RIS** — Skill üretmez, doğrudan
  endpoint'ten alır
- 🔬 **CrossRef doğrulama** — Opsiyonel DOI tutarlılık kontrolü
- 🔁 **Tekrar tespiti** — DOI + tez_no + fuzzy matching
- 📥 **PDF indirme** — İzinli tezler + CC BY-NC makaleler
- 📊 **Audit log** — SHA-256 hash ile kanıt zinciri
- 🤝 **Saygılı scraping** — Rate limit + robots.txt uyumu

## 📦 Kurulum

### Claude.ai (Web/Mobil)

[`INSTALL_CLAUDE_AI.md`](INSTALL_CLAUDE_AI.md) — ZIP yükleyerek tek
adımda kurulum.

### Claude Code (Yerel: Mac/Linux)

[`INSTALL_CLAUDE_CODE.md`](INSTALL_CLAUDE_CODE.md) — Git clone ile
yerel kurulum, çoklu makine senkronizasyonu.

### Standalone Python

```bash
git clone https://github.com/mustafasneu/turkce-akademik-tarayici.git
cd turkce-akademik-tarayici
pip install -r requirements.txt
```

## 🚀 Hızlı Başlangıç

```python
from tezara import TezaraSearch, TezaraSearchFilters, TezaraThesisDetail
from shared.citation_export import export_apa7_list

# 1. Arama
filters = TezaraSearchFilters(
    q="iklim adaleti",
    thesis_types=["Doktora"],
    year_min=2018,
)
results = list(TezaraSearch().search_all(filters, max_results=50))

# 2. Detay metaveri
detail = TezaraThesisDetail()
metadatas = [detail.fetch(r.tez_no)[0] for r in results]
metadatas = [m for m in metadatas if m]

# 3. APA7 atıf listesi
export_apa7_list(metadatas, "iklim_adaleti_apa7.txt")
```

## 📂 Proje Yapısı

```
turkce-akademik-tarayici/
├── SKILL.md                    # Claude skill manifest
├── requirements.txt            # Python bağımlılıkları
├── tezara/                     # Tezara modülü
│   ├── search.py               # Gelişmiş filtreli arama
│   ├── thesis_detail.py        # Tek tez metaveri parse
│   └── pdf_download.py         # İzinli PDF indirme
├── dergipark/                  # DergiPark modülü
│   ├── search.py               # Gelişmiş arama (operatör desteği)
│   ├── article_metadata.py     # citation_* meta tag parse
│   ├── citation_fetch.py       # Resmi BibTeX/RIS endpoint
│   └── pdf_download.py         # CC BY-NC PDF indirme
├── shared/                     # Ortak modüller
│   ├── http_client.py          # Saygılı HTTP (rate limit + audit)
│   ├── audit.py                # Provenance log (JSONL)
│   ├── citation_export.py      # Tezara için 5 format atıf
│   ├── deduplication.py        # DOI + fuzzy tekrar tespiti
│   └── crossref_verify.py      # Opsiyonel DOI doğrulama
├── examples/                   # Workflow şablonları
│   ├── bibliometric_workflow.md
│   ├── prisma_workflow.md
│   ├── tubitak_basvuru_workflow.md
│   └── karma_kaynak_workflow.md
├── INSTALL_CLAUDE_AI.md        # Web kurulum
├── INSTALL_CLAUDE_CODE.md      # Yerel kurulum
├── README.md                   # Bu dosya
└── LICENSE                     # MIT
```

## 🛡️ Halüsinasyon-Sıfır Prensibi

Skill üç katmanlı koruma sağlar:

### Katman 1 — Hard Rule
- Sadece **gerçekten fetch edilen** URL'lerden gelen veri kullanılır
- LLM hafızasından gelen hiçbir alan kabul edilmez
- Eksik alan = `null` (uydurma yok)

### Katman 2 — Çapraz Doğrulama (opsiyonel)
- DOI varsa CrossRef API ile yazar/yıl/dergi tutarlılık kontrolü
- Tutarsızlık → flag + manuel inceleme uyarısı

### Katman 3 — Audit Log
- Her fetch için JSON kaydı: URL, timestamp, SHA-256 hash, alanlar
- Reviewer "bu atıf nereden?" sorabilir → tam kanıt zinciri

## 📋 Workflow Şablonları

| Şablon | Kullanım |
|---|---|
| [`bibliometric_workflow.md`](examples/bibliometric_workflow.md) | Bir alanın yıllara göre yayın hacmi, en aktif yazar/üniversite |
| [`prisma_workflow.md`](examples/prisma_workflow.md) | PRISMA 2020 uyumlu sistematik literatür taraması |
| [`tubitak_basvuru_workflow.md`](examples/tubitak_basvuru_workflow.md) | TÜBİTAK 1001/3501/ARDEB için literatür hazırlama |
| [`karma_kaynak_workflow.md`](examples/karma_kaynak_workflow.md) | Tezara + DergiPark birleştirme, yazar/kurum analizi |

## 🎓 Akademik Kullanım Senaryoları

- ✅ TÜBİTAK 1001 başvurusu için literatür incelemesi
- ✅ Doçentlik dosyası için yayın matrisi
- ✅ SSCI/Scopus makale için Türkçe atıf hazırlama
- ✅ PRISMA sistematik tarama
- ✅ Bibliometric çalışmalar (LDA, NMF, K-Means)
- ✅ Tek bir konunun tez + makale evrimi analizi
- ✅ Bir araştırmacının tüm yayınlarını konsolide etme

## ⚠️ Bilinen Sınırlamalar

- **Tezara arama parse'ı heuristic** — düz HTML olduğu için %95-98
  doğruluk; eski/garip formatlı tezlerde bazı alanlar eksik kalabilir
- **DergiPark dergi çeşitliliği** — 3000+ dergi farklı tema
  kullanabilir; `citation_*` meta tag'leri standart, ama bazı eski
  dergilerde eksiklik olabilir
- **PDF lisansları**:
  - Tezara: Sadece yazar izinliyse
  - DergiPark: Çoğunlukla CC BY-NC (her makalede ayrı kontrol)
- **Rate limit**: 1.5 saniye/istek (saygılı scraping)
- **Bu skill İngilizce/uluslararası kaynaklar için DEĞİL** — onlar
  için Scholar Gateway, Consensus, PubMed MCP'leri kullanın

## 🤝 Katkıda Bulunma

Issue açın veya PR gönderin: https://github.com/mustafasneu/turkce-akademik-tarayici

## 📄 Lisans

MIT License — [`LICENSE`](LICENSE) dosyasına bakın.

## 🙏 Teşekkürler

- [Yekta Güngör](https://github.com/yekta) — [Tezara](https://tezara.org)
  açık kaynak platformu için
- [TÜBİTAK ULAKBİM](https://ulakbim.tubitak.gov.tr/) —
  [DergiPark](https://dergipark.org.tr) altyapısı için

## 📚 Atıf

Bu skill'i akademik bir çalışmada kullanırsanız:

```bibtex
@software{turkce_akademik_tarayici_2026,
  author = {Sönmez, Mustafa},
  title = {Türkçe Akademik Tarayıcı: Halüsinasyon-Sıfır Akademik Veri Çıkarma},
  year = {2026},
  url = {https://github.com/mustafasneu/turkce-akademik-tarayici},
  license = {MIT},
}
```
