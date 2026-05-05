"""
Tezara — Tek Tez Detay Parser

URL pattern: tezara.org/theses/{tez_no}

Halüsinasyon-Sıfır Prensibi:
- HTML'de bulunmayan alan → None (uydurma yok)
- "Belirtilmemiş." string'i → None (Tezara'nın eksik veri konvansiyonu)
- Çoklu danışman/konu → liste (boşsa boş liste)
- Tüm metadata source_url + content_hash ile beraber döner
"""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from typing import Optional

from bs4 import BeautifulSoup

from shared.http_client import (
    FetchResult,
    RespectfulHttpClient,
    get_default_client,
)

logger = logging.getLogger(__name__)


# Tezara'nın "veri yok" konvansiyonu
EMPTY_VALUES = {"Belirtilmemiş.", "Belirtilmemiş", "-", ""}


@dataclass
class ThesisMetadata:
    """Bir Tezara tezinin tam metadata'sı.

    Halüsinasyon-Sıfır: Tüm Optional alanlar HTML'de bulunmazsa None
    döner; LLM'in tahminiyle doldurulmaz.
    """

    # Kanonik kimlikler
    tez_no: str
    source_url: str

    # Yazar ve başlık
    yazar: Optional[str] = None
    baslik_tr: Optional[str] = None
    baslik_en: Optional[str] = None

    # Akademik bilgiler
    danismanlar: list[str] = field(default_factory=list)
    tez_turu: Optional[str] = None  # Doktora/Yüksek Lisans/Tıpta Uzmanlık/Sanatta Yeterlilik
    yil: Optional[int] = None
    dil: Optional[str] = None

    # Kurumsal bilgiler
    universite: Optional[str] = None
    enstitu: Optional[str] = None
    ana_bilim_dali: Optional[str] = None
    bilim_dali: Optional[str] = None

    # Konu/Anahtar kelime
    konular_tr: list[str] = field(default_factory=list)
    konular_en: list[str] = field(default_factory=list)
    anahtar_kelimeler: list[str] = field(default_factory=list)

    # İçerik
    sayfa_sayisi: Optional[int] = None
    ozet_tr: Optional[str] = None
    ozet_en: Optional[str] = None

    # PDF
    pdf_url: Optional[str] = None
    pdf_erisim: Optional[str] = None  # "izinli" | "kapali" | "bilinmiyor"

    # Audit / provenance
    fetched_at: Optional[str] = None
    content_hash: Optional[str] = None

    # Bonus: benzer tezler (sadece tez_no listesi)
    benzer_tezler: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class TezaraThesisDetail:
    """Tek bir Tezara tezini fetch edip parse eder."""

    BASE_URL = "https://tezara.org"

    def __init__(self, client: Optional[RespectfulHttpClient] = None):
        self.client = client or get_default_client()

    @staticmethod
    def _normalize(value: Optional[str]) -> Optional[str]:
        """Boş/Belirtilmemiş değerleri None'a çevirir."""
        if value is None:
            return None
        cleaned = value.strip()
        if cleaned in EMPTY_VALUES:
            return None
        return cleaned

    @staticmethod
    def _parse_int(value: Optional[str]) -> Optional[int]:
        """Sayfa sayısı/yıl gibi int alanları güvenle parse eder."""
        if value is None:
            return None
        cleaned = value.strip()
        if cleaned in EMPTY_VALUES:
            return None
        # "274 sayfa" gibi format için sadece rakamları al
        match = re.search(r"\d+", cleaned)
        if match:
            try:
                return int(match.group())
            except ValueError:
                return None
        return None

    @staticmethod
    def _split_list(value: Optional[str]) -> list[str]:
        """Virgülle/ayraçla ayrılmış string'i temiz listeye çevirir."""
        if value is None:
            return []
        cleaned = value.strip()
        if cleaned in EMPTY_VALUES:
            return []
        # Virgül ya da " - " ile ayır, boş ve "Belirtilmemiş" filtrele
        parts = re.split(r"[,;]|\s+-\s+", cleaned)
        result = []
        for p in parts:
            p = p.strip()
            if p and p not in EMPTY_VALUES:
                result.append(p)
        return result

    def _parse_label_value_list(
        self, soup: BeautifulSoup
    ) -> dict[str, str]:
        """Tezara detay sayfasındaki numaralı liste yapısını parse eder.

        HTML yapısı:
            <ol>
              <li>Tez No: 146683</li>
              <li>Yazar: FETHİ GÜNGÖR</li>
              <li>Danışmanlar: YRD. DOÇ. DR. BURHAN BALOĞLU</li>
              ...
            </ol>

        Veya benzer "Etiket: değer" yapıları.
        """
        result: dict[str, str] = {}

        # Önce tüm <li> elementlerini topla
        for li in soup.find_all("li"):
            text = li.get_text(separator=" ", strip=True)
            if ":" in text:
                # "Etiket: Değer" formatı
                # İlk : karakterine kadar etiket, sonrası değer
                label, _, value = text.partition(":")
                label = label.strip()
                value = value.strip()
                if label and value:
                    # Aynı etiket zaten varsa, ilkini koru (sayfanın
                    # başındaki ana liste önceliklidir)
                    if label not in result:
                        result[label] = value
        return result

    def _extract_meta_tag(
        self, soup: BeautifulSoup, name: str
    ) -> Optional[str]:
        """OpenGraph / standart meta tag'lerden değer çeker.

        Yedek parse kaynağı: ana içerik parse edilemezse meta tag'ler
        kullanılır (örn. meta-author, meta-description).
        """
        tag = soup.find("meta", attrs={"name": name})
        if tag and tag.get("content"):
            return tag["content"].strip()
        # OpenGraph property formatı
        tag = soup.find("meta", attrs={"property": name})
        if tag and tag.get("content"):
            return tag["content"].strip()
        return None

    def _extract_abstracts(
        self, soup: BeautifulSoup
    ) -> tuple[Optional[str], Optional[str]]:
        """TR ve EN özetleri çıkarır.

        Tezara yapısı:
            <h3>Özet</h3>
            <p>Türkçe özet...</p>
            <h3>Özet (Çeviri)</h3>
            <p>İngilizce özet...</p>
        """
        ozet_tr: Optional[str] = None
        ozet_en: Optional[str] = None

        for header in soup.find_all(["h2", "h3", "h4"]):
            header_text = header.get_text(strip=True).lower()
            # Sonraki kardeş elemanlardan metni topla
            content_parts = []
            sibling = header.find_next_sibling()
            while sibling and sibling.name not in ["h2", "h3", "h4"]:
                if sibling.name in ["p", "div"]:
                    text = sibling.get_text(separator=" ", strip=True)
                    if text:
                        content_parts.append(text)
                sibling = sibling.find_next_sibling()

            content = " ".join(content_parts).strip()
            if not content:
                continue

            if header_text == "özet" and ozet_tr is None:
                ozet_tr = content
            elif "çeviri" in header_text or "translation" in header_text:
                ozet_en = content
            elif header_text == "abstract" and ozet_en is None:
                ozet_en = content

        return ozet_tr, ozet_en

    def _extract_pdf_url(
        self, soup: BeautifulSoup
    ) -> tuple[Optional[str], str]:
        """PDF indirme linkini ve erişim durumunu döner.

        Returns:
            (pdf_url, erisim) — erisim: "izinli" | "kapali" | "bilinmiyor"
        """
        # "PDF İndir" linkini ara
        for a in soup.find_all("a"):
            text = a.get_text(strip=True).lower()
            href = a.get("href", "")
            if "pdf indir" in text or "pdf" == text:
                if href:
                    # YÖK'e yönlendiriyorsa = izinli
                    if "tez.yok.gov.tr" in href:
                        return href, "izinli"
                    return href, "bilinmiyor"
        return None, "kapali"

    def _extract_similar_theses(self, soup: BeautifulSoup) -> list[str]:
        """Sayfa sonundaki "Benzer Tezler" bölümünden tez_no listesi
        çıkarır."""
        similar: list[str] = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            match = re.search(r"/theses/(\d+)", href)
            if match:
                tez_no = match.group(1)
                if tez_no not in similar:
                    similar.append(tez_no)
        # İlk eleman genelde mevcut tez kendisi olabilir, parse'ı
        # yapan kod bunu filtreleyebilir. Burada tüm bağlantıları
        # döneriz.
        return similar

    def fetch(self, tez_no: str | int) -> tuple[Optional[ThesisMetadata], FetchResult]:
        """Tek bir tezi fetch edip parse eder.

        Args:
            tez_no: Tezara kanonik tez numarası

        Returns:
            (metadata, fetch_result) — fetch başarısızsa metadata=None
        """
        url = f"{self.BASE_URL}/theses/{tez_no}"
        result = self.client.fetch(url)

        if not result.success or result.text is None:
            logger.warning(f"Tez {tez_no} fetch edilemedi: {result.error}")
            return None, result

        soup = BeautifulSoup(result.text, "lxml")

        # Ana label-değer listesini parse et
        labels = self._parse_label_value_list(soup)

        # Başlık (TR ve EN)
        baslik_tr: Optional[str] = None
        baslik_en: Optional[str] = None

        # H1 tipik olarak TR başlık
        h1 = soup.find("h1")
        if h1:
            baslik_tr = h1.get_text(strip=True)

        # H2 tipik olarak EN başlık çevirisi
        h2 = soup.find("h2")
        if h2:
            en_text = h2.get_text(strip=True)
            # "Başlık çevirisi yok" gibi varsayılanları filtrele
            if en_text and "çeviri" not in en_text.lower():
                baslik_en = en_text

        # Özetleri çek
        ozet_tr, ozet_en = self._extract_abstracts(soup)

        # PDF
        pdf_url, pdf_erisim = self._extract_pdf_url(soup)

        # Benzer tezler — bu tezin kendi numarasını filtrele
        similar = self._extract_similar_theses(soup)
        tez_no_str = str(tez_no)
        similar = [t for t in similar if t != tez_no_str]

        # Konular: HTML'de "Konular: A, B, C, D" formatında
        # TR ve EN konular karışık geliyor; ikisini de saklarız
        # Tezara konvansiyonu: "Sosyoloji, Uluslararası İlişkiler,
        # Sociology, International Relations" — TR'ler önce gelir
        konular_tum = self._split_list(labels.get("Konular"))

        # Yedek: meta-keywords'den konular
        meta_kw = self._extract_meta_tag(soup, "keywords")
        if not konular_tum and meta_kw:
            konular_tum = self._split_list(meta_kw)

        # Yedek: yazar adı meta tag'den (HTML'de eksikse)
        yazar = self._normalize(labels.get("Yazar"))
        if not yazar:
            yazar = self._normalize(self._extract_meta_tag(soup, "author"))

        # Yıl: published_time meta tag'den de gelebilir
        yil = self._parse_int(labels.get("Yıl"))
        if yil is None:
            published = self._extract_meta_tag(soup, "article:published_time")
            if published:
                yil_match = re.match(r"^(\d{4})", published)
                if yil_match:
                    yil = int(yil_match.group(1))

        # Yayıncı = üniversite olabilir (meta-publisher yedek)
        universite = self._normalize(labels.get("Üniversite"))
        if not universite:
            universite = self._normalize(self._extract_meta_tag(soup, "publisher"))

        metadata = ThesisMetadata(
            tez_no=tez_no_str,
            source_url=result.url,
            yazar=yazar,
            baslik_tr=baslik_tr,
            baslik_en=baslik_en,
            danismanlar=self._split_list(labels.get("Danışmanlar")),
            tez_turu=self._normalize(labels.get("Tez Türü")),
            yil=yil,
            dil=self._normalize(labels.get("Dil")),
            universite=universite,
            enstitu=self._normalize(labels.get("Enstitü")),
            ana_bilim_dali=self._normalize(labels.get("Ana Bilim Dalı")),
            bilim_dali=self._normalize(labels.get("Bilim Dalı")),
            konular_tr=konular_tum,  # Karışık liste, ayrıştırma post-process
            konular_en=[],  # İleride NLP ile ayrıştırılabilir
            anahtar_kelimeler=self._split_list(
                labels.get("Anahtar Kelimeler")
            ),
            sayfa_sayisi=self._parse_int(labels.get("Sayfa Sayısı")),
            ozet_tr=ozet_tr,
            ozet_en=ozet_en,
            pdf_url=pdf_url,
            pdf_erisim=pdf_erisim,
            fetched_at=result.fetched_at,
            content_hash=result.content_hash,
            benzer_tezler=similar[:5],  # İlk 5
        )

        return metadata, result
