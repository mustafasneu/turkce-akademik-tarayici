# Claude Code (Yerel) Kurulum Rehberi

Bu rehber, **Türkçe Akademik Tarayıcı** skill'ini yerel makinelerinize
(Mac Studio, Ubuntu server, Linux laptop) Claude Code üzerinden
kurmak içindir.

## Avantajlar (Claude.ai'a göre)

| Özellik | Claude.ai | Claude Code (Yerel) |
|---|---|---|
| Veri saklama | Container geçici | Yerel disk kalıcı |
| Toplu indirme | ~1000 sınırı | Sınırsız |
| Hızlı tekrar | Her sohbet taze | Cache var |
| Büyük PDF indirme | Sınırlı | Sınırsız |
| Audit log | Sohbet sonu silinir | Yerel disk kalıcı |
| Standalone Python kullanımı | Yok | Var (skill olmadan da) |

## Ön Koşullar

- **Claude Code** kurulu (`claude` komutu çalışmalı)
- **Python 3.9+** (3.10+ tavsiye edilir)
- **pip** veya **uv** paket yöneticisi
- **Git** (repo clone için)

## Kurulum Adımları

### 1. Repo'yu clone et

```bash
cd ~/projects  # ya da tercih ettiğiniz konum
git clone https://github.com/mustafasneu/turkce-akademik-tarayici.git
cd turkce-akademik-tarayici
```

### 2. Python sanal ortam (önerilen)

```bash
# Mac/Linux
python3 -m venv .venv
source .venv/bin/activate

# Bağımlılıkları yükle
pip install -r requirements.txt
```

### 3. Skill'i Claude Code'a tanıt

Claude Code, skill'leri `~/.claude/skills/` klasöründen yükler.

**Yöntem A — Symlink (önerilen, güncellemeler otomatik):**

```bash
mkdir -p ~/.claude/skills
ln -s "$(pwd)" ~/.claude/skills/turkce-akademik-tarayici
```

**Yöntem B — Kopyalama:**

```bash
mkdir -p ~/.claude/skills
cp -r . ~/.claude/skills/turkce-akademik-tarayici
```

### 4. Doğrulama

```bash
claude
```

Açılan REPL'de:

```
Skill listesini göster
```

`turkce-akademik-tarayici` listede görünmeli.

### 5. Test çalıştır

```
Tezara'da "yapay zeka eğitim" araması yap, ilk 5 sonucu göster
```

## Çoklu Makine Senkronizasyonu

Mustafa'nın setup'ı: Mac Studio M4 Max + Ubuntu server + Linux laptop.
Üçüne de aynı skill'i kurmak için:

### Strateji 1 — Git pull (her makinede ayrı clone)

```bash
# Mac Studio
cd ~/projects && git clone https://github.com/mustafasneu/turkce-akademik-tarayici.git
ln -s ~/projects/turkce-akademik-tarayici ~/.claude/skills/turkce-akademik-tarayici

# Ubuntu server (SSH ile)
ssh user@ubuntu-server
cd ~/projects && git clone https://github.com/mustafasneu/turkce-akademik-tarayici.git
ln -s ~/projects/turkce-akademik-tarayici ~/.claude/skills/turkce-akademik-tarayici

# Linux laptop
cd ~/projects && git clone https://github.com/mustafasneu/turkce-akademik-tarayici.git
ln -s ~/projects/turkce-akademik-tarayici ~/.claude/skills/turkce-akademik-tarayici
```

Güncelleme zamanı:

```bash
# Her makinede
cd ~/projects/turkce-akademik-tarayici && git pull
```

### Strateji 2 — rsync (tek master makineden dağıtım)

```bash
# Master: Mac Studio
rsync -avz --exclude '.venv' --exclude '__pycache__' \
    ~/projects/turkce-akademik-tarayici/ \
    user@ubuntu-server:~/projects/turkce-akademik-tarayici/

rsync -avz --exclude '.venv' --exclude '__pycache__' \
    ~/projects/turkce-akademik-tarayici/ \
    user@linux-laptop:~/projects/turkce-akademik-tarayici/
```

## Standalone Python Kullanımı (Skill Olmadan)

Skill bir Python paketi olduğu için, Claude Code dışında doğrudan
script olarak da kullanabilirsiniz:

### Örnek 1: Hızlı bir tez taraması

```python
# search_tezler.py
from tezara import TezaraSearch, TezaraSearchFilters
from shared.citation_export import export_bibtex
from tezara import TezaraThesisDetail

filters = TezaraSearchFilters(
    q="iklim adaleti",
    thesis_types=["Doktora"],
    year_min=2018,
)

results = list(TezaraSearch().search_all(filters, max_results=100))
print(f"Bulunan tez sayısı: {len(results)}")

# Detay metaveri çek
detail = TezaraThesisDetail()
metadatas = []
for r in results:
    meta, _ = detail.fetch(r.tez_no)
    if meta:
        metadatas.append(meta)

# BibTeX olarak kaydet
export_bibtex(metadatas, "iklim_adaleti.bib")
```

Çalıştırma:

```bash
cd ~/projects/turkce-akademik-tarayici
source .venv/bin/activate
python search_tezler.py
```

### Örnek 2: DergiPark toplu BibTeX

```python
# dergipark_bib.py
from dergipark import DergiParkSearch, DergiParkSearchFilters, DergiParkCitationFetcher

filters = DergiParkSearchFilters(q="duygu analizi", year_min=2020)
results = list(DergiParkSearch().search_all(filters, max_results=50))

article_ids = [r.article_id for r in results]
fetcher = DergiParkCitationFetcher()
fetcher.fetch_batch_bibtex(article_ids, "duygu_analizi.bib")
```

## AGÜ Proje Takip Sistemi Entegrasyonu

Mustafa'nın Ubuntu server'daki proje takip sistemiyle (OpenProject +
Qwen3-8B + Chainlit + PostgreSQL) entegrasyon önerileri:

### Cron job ile haftalık literatür güncellemesi

```bash
# /etc/cron.weekly/literatur_update
#!/bin/bash
cd /home/mustafa/projects/turkce-akademik-tarayici
source .venv/bin/activate

# Her aktif proje için literatür taraması
python scripts/weekly_update.py
```

### PostgreSQL'e otomatik kayıt

`shared/audit.py`'nin JSONL çıktısını PostgreSQL'e import etmek için:

```python
import json
import psycopg
from shared.audit import read_audit_log

records = read_audit_log("./output/provenance_20260505.jsonl")

with psycopg.connect("dbname=projects user=mustafa") as conn:
    with conn.cursor() as cur:
        for r in records:
            cur.execute(
                "INSERT INTO literatur (citation_id, source_url, "
                "fetched_at, source, operation, content_hash) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    r.get("citation_id"),
                    r.get("source_url"),
                    r.get("fetched_at"),
                    r.get("source"),
                    r.get("operation"),
                    r.get("raw_html_hash"),
                ),
            )
```

## Performans İpuçları

### Mac Studio M4 Max (64GB)

```python
# httpx async kullanarak paralel scraping (gelecek sürümde)
# Şu an için: çoklu Python process

import multiprocessing as mp

def fetch_one(tez_no):
    from tezara import TezaraThesisDetail
    detail = TezaraThesisDetail()
    meta, _ = detail.fetch(tez_no)
    return meta

with mp.Pool(processes=4) as pool:
    metadatas = pool.map(fetch_one, tez_nolari)
```

**Not:** Saygılı scraping için 4 process'ten fazla **kullanmayın**.
Tezara/DergiPark sunucularına yük bindirmemek için.

### Ubuntu Server (96GB RAM)

96GB RAM ile büyük bibliometric analizler:

```python
import pandas as pd

# 50.000 tez metadata'sını rahatlıkla bellekte tutabilir
df = pd.DataFrame([m.to_dict() for m in tum_metadatalar])
df.to_parquet("./output/tum_tezler.parquet")  # parquet daha verimli
```

## Sorun Giderme

### Modül bulunamadı

```bash
# requirements.txt'i tekrar yükle
pip install -r requirements.txt
```

### Rate limit / 429 hatası

`shared/http_client.py` içinde `DEFAULT_DELAY_SECONDS` değerini artırın:

```python
DEFAULT_DELAY_SECONDS = 3.0  # 1.5'tan 3.0'a
```

### SSL sertifika hatası (Ubuntu)

```bash
sudo apt-get update
sudo apt-get install ca-certificates
```

### Türkçe karakter sorunu

Tüm dosyalar UTF-8. Eğer terminal'de bozuk gösterirse:

```bash
export LANG=tr_TR.UTF-8
export LC_ALL=tr_TR.UTF-8
```

## Güncelleme

```bash
cd ~/projects/turkce-akademik-tarayici
git pull
pip install -r requirements.txt --upgrade
```

## Lisans

MIT — `LICENSE` dosyasına bakın.
