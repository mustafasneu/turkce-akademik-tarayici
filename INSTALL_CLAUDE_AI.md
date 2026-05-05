# Claude.ai (Web / Mobil) Kurulum Rehberi

Bu rehber, **Türkçe Akademik Tarayıcı** skill'ini Claude.ai web ve mobil
arayüzüne yüklemek içindir. Bir kez yüklediğinizde **her sohbette**
ve **her projede** otomatik olarak kullanılabilir hale gelir.

## Ön Koşullar

- Claude.ai aboneliği: **Free, Pro, Max, Team, veya Enterprise** (Free
  dahil tüm planlar destekler)
- **Code Execution** özelliği açık olmalı (Settings → Capabilities →
  Code Execution)

## Kurulum Adımları

### 1. Skill ZIP dosyasını indir

`turkce-akademik-tarayici.zip` dosyasını edinin. Bu dosya:
- `SKILL.md`
- `requirements.txt`
- `tezara/`, `dergipark/`, `shared/`, `examples/` klasörleri
- `LICENSE`, `README.md`

içerir.

### 2. Claude.ai'da skill yükleme

1. **Claude.ai** açın → sağ üst profil ikonu
2. **Settings** → **Capabilities** → **Skills** sekmesine gidin
   - (Alternatif yol: **Customize** → **Skills**)
3. **+ Create skill** veya **Upload custom skill** butonuna tıklayın
4. **`turkce-akademik-tarayici.zip`** dosyasını seçin
5. Yükleme tamamlandığında skill listenizde görünecek
6. Toggle'ı **açık** konuma getirin

### 3. Doğrulama

Yeni bir sohbet açın ve şu örnek sorguyu yazın:

```
Tezara'da "yapay zeka" konusunda 2023 doktora tezlerini tara
```

Skill otomatik olarak devreye girmeli ve şu adımları yapmalı:
- Skill'in `SKILL.md`'sini okuduğunu belirtir
- Tezara'da arama yapar
- Sonuçları kanonik URL'leriyle döner

## Kullanım Örnekleri

### Örnek 1: Tezara taraması

```
DergiPark'ta son 3 yılda yayınlanmış "duygu analizi Türkçe" makalelerini
bul, BibTeX olarak ver
```

### Örnek 2: Karma kaynak

```
"İklim adaleti" konusunda hem Tezara'da hem DergiPark'ta arama yap,
tekrarları temizle, APA7 listesi hazırla
```

### Örnek 3: PDF indirme

```
Tezara'da "blokzincir hukuku" araması yap, izinli olan tezlerin
PDF'lerini indir
```

## Önemli Notlar

### Veri Kalıcılığı

- Skill'in **kendisi** kalıcıdır: Bir kere yüklediğinizde tüm
  sohbetlerinizde kullanılabilir
- Skill'in **çıktıları** (Excel, BibTeX, PDF) sohbet'in container'ında
  geçici saklanır
- Önemli çıktıları **Google Drive'a kaydedin** veya **Cowork** ile
  kalıcı yapın

### Sohbet Sınırları

- Her sohbet kendi container'ında çalışır
- Skill her sohbette taze veri çeker (cache yok) — bu **iyi bir şey**
  çünkü:
  - Halüsinasyon-sıfır prensibi korunur
  - Veri her zaman güncel olur
  - Önceki sohbetin "kalıntısı" gelmez

### Rate Limit

Skill saygılı scraping için **1.5 saniye gecikme** uygular. Yani:
- 100 tez taraması ~3 dakika
- 1000 tez taraması ~30 dakika

Toplu büyük indirmeler için **Claude Code** sürümünü kullanın
(yerel makinenizde — `INSTALL_CLAUDE_CODE.md`).

## Sorun Giderme

### Skill tetiklenmiyor

- Sohbette anahtar kelime kullanın: "Tezara", "DergiPark", "tez tara",
  "Türkçe makale"
- Code Execution'ın açık olduğundan emin olun
- Settings → Skills'te toggle'ın açık olduğunu kontrol edin

### "Module not found" hatası

`requirements.txt`'teki paketler ilk çalıştırmada otomatik yüklenir.
Eğer hata görürseniz, sohbet'te:

```
Python paketlerini yükle: pip install -r requirements.txt --break-system-packages
```

### Yavaş yanıt

Tezara/DergiPark sunucularına saygılı scraping yapıyoruz (1.5 saniye
gecikme). Büyük tarama işleri için sabırlı olun veya yerel sürümü
(Claude Code) kullanın.

### Engellenen domain hatası

Skill, robots.txt'ye uygun çalışır. Eğer "Engelli yol" hatası alırsanız,
fetch etmeye çalıştığınız URL skill'in kuralları dışındadır
(`/admin`, `/api/internal` vb.).

## Güncelleme

Skill'i güncellemek için:
1. Settings → Skills → eski sürümü "..." menüsünden **Delete**
2. Yeni ZIP'i tekrar yükleyin

Veya doğrudan **GitHub repo**'dan yeni sürüm: bu skill `MIT` lisanslıdır
ve `https://github.com/mustafasneu/turkce-akademik-tarayici` üzerinden
güncellenir.

## Destek

- Issue açmak için: GitHub repo
- Skill kaynağı: `SKILL.md`
- Workflow örnekleri: `examples/` klasörü
