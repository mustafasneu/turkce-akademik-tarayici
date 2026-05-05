"""
DergiPark — Tek Makale Metaveri Parser

URL pattern: dergipark.org.tr/tr/pub/{dergi}/article/{id}

Halüsinasyon-Sıfır Prensibi:
- Birincil kaynak: citation_* meta tag'leri (Google Scholar standardı)
- Yedek kaynak: Dublin Core (DC.*) meta tag'leri (OAI-PMH uyumlu)
- HTML'de bulunmayan alan → None (uydurma yok)
- Tüm metadata kanonik kaynaktan, parse edilmiş

DergiPark Özellikleri:
- ULAKBIM altyapısı, Google Scholar uyumlu
- Çoklu yazar (her biri kendi citation_author + citation_author_orcid)
- DOI çoğu makalede mevcut
- Tam kaynakça listesi (citation_reference, çoklu)
- Lisans bilgisi sayfa altında (genelde CC BY-NC)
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


@dataclass
class ArticleAuthor:
    """Bir makalenin yazarı (DergiPark çoklu yazarı her biri ayrı tag)."""

    full_name: str
    institution: Optional[str] = None
    orcid: Optional[str] = None  # Format: 0000-0000-0000-0000

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ArticleMetadata:
    """Bir DergiPark makalesinin tam metadata'sı.

    Halüsinasyon-Sıfır: Tüm Optional alanlar HTML'de bulunmazsa None
    döner; LLM'in tahminiyle doldurulmaz.
    """

    # Kanonik kimlikler
    article_id: str  # DergiPark makale ID'si
    journal_slug: str  # URL'deki dergi slug'ı (örn: "akufemubid")
    source_url: str

    # Temel metadata
    doi: Optional[str] = None
    title: Optional[str] = None  # Birincil dilde başlık
    title_tr: Optional[str] = None
    title_en: Optional[str] = None

    # Yazarlar
    authors: list[ArticleAuthor] = field(default_factory=list)

    # Dergi bilgileri
    journal_title: Optional[str] = None
    issn: Optional[str] = None
    volume: Optional[str] = None
    issue: Optional[str] = None
    first_page: Optional[str] = None
    last_page: Optional[str] = None
    publisher: Optional[str] = None

    # Tarihler
    publication_date: Optional[str] = None  # ISO format YYYY-MM-DD
    early_view_date: Optional[str] = None
    submission_date: Optional[str] = None
    acceptance_date: Optional[str] = None

    # İçerik
    language: Optional[str] = None  # ISO 639-1: "tr", "en"
    abstract: Optional[str] = None  # Birincil dil
    abstract_tr: Optional[str] = None
    abstract_en: Optional[str] = None
    keywords: list[str] = field(default_factory=list)
    keywords_tr: list[str] = field(default_factory=list)
    keywords_en: list[str] = field(default_factory=list)

    # PDF
    pdf_url: Optional[str] = None
    pdf_full_url: Optional[str] = None  # Tam URL (relatif → mutlak)

    # Makale türü ve sınıflama
    article_type: Optional[str] = None  # "Araştırma Makalesi", "Derleme", vb.
    subjects: list[str] = field(default_factory=list)

    # Lisans
    license: Optional[str] = None  # örn: "CC BY-NC 4.0"
    license_url: Optional[str] = None

    # Atıf ağı
    references: list[str] = field(default_factory=list)  # citation_reference (raw)
    cited_by_count: Optional[int] = None  # Crossref atıf sayısı
    cited_by_dois: list[str] = field(default_factory=list)

    # Audit / provenance
    fetched_at: Optional[str] = None
    content_hash: Optional[str] = None

    def to_dict(self) -> dict:
        result = asdict(self)
        result["authors"] = [a.to_dict() for a in self.authors] if self.authors else []
        return result


class DergiParkArticle:
    """Tek bir DergiPark makalesini fetch edip parse eder."""

    BASE_URL = "https://dergipark.org.tr"

    def __init__(self, client: Optional[RespectfulHttpClient] = None):
        self.client = client or get_default_client()

    @staticmethod
    def _get_meta(
        soup: BeautifulSoup,
        name: str,
        attr: str = "name",
    ) -> Optional[str]:
        """Tek bir meta tag değerini çeker."""
        tag = soup.find("meta", attrs={attr: name})
        if tag and tag.get("content"):
            return tag["content"].strip() or None
        return None

    @staticmethod
    def _get_meta_all(
        soup: BeautifulSoup,
        name: str,
        attr: str = "name",
    ) -> list[str]:
        """Aynı isimde tüm meta tag'leri (çoklu yazar gibi) toplar.

        DergiPark çoklu yazar, çoklu kaynak gibi alanları aynı isimde
        birden fazla meta tag olarak verir. Sırası önemlidir
        (yazar/kurum/orcid eşleşmesi için).
        """
        values: list[str] = []
        tags = soup.find_all("meta", attrs={attr: name})
        for tag in tags:
            content = tag.get("content", "").strip()
            if content:
                values.append(content)
        return values

    @staticmethod
    def _split_keywords(value: Optional[str]) -> list[str]:
        """citation_keywords formatı: 'kelime1;kelime2;kelime3'

        Bazı dergiler virgülle ayırır, ikisini de destekleyelim.
        """
        if not value:
            return []
        # Önce noktalı virgül, yoksa virgül
        if ";" in value:
            parts = value.split(";")
        else:
            parts = value.split(",")
        result: list[str] = []
        for p in parts:
            p = p.strip()
            if p:
                result.append(p)
        return result

    @staticmethod
    def _parse_int(value: Optional[str]) -> Optional[int]:
        """Atıf sayısı gibi integer alanları güvenle parse eder."""
        if value is None:
            return None
        match = re.search(r"\d+", value)
        if match:
            try:
                return int(match.group())
            except ValueError:
                return None
        return None

    def _extract_authors(self, soup: BeautifulSoup) -> list[ArticleAuthor]:
        """Yazarları, kurumlarını ve ORCID'lerini eşleştirir.

        DergiPark'ta sıralama paraleldir:
            citation_author[0] ↔ citation_author_institution[0] ↔ citation_author_orcid[0]
        """
        names = self._get_meta_all(soup, "citation_author")
        institutions = self._get_meta_all(soup, "citation_author_institution")
        orcids = self._get_meta_all(soup, "citation_author_orcid")

        authors: list[ArticleAuthor] = []
        for i, name in enumerate(names):
            inst = institutions[i] if i < len(institutions) else None
            orcid = orcids[i] if i < len(orcids) else None

            # ORCID'i normalize et (sadece sayı + tire formatı)
            if orcid:
                # ORCID formatı: 0000-0000-0000-000X
                clean = re.sub(r"[^\dX-]", "", orcid)
                # Tam URL gelirse, sadece son parçayı al
                if "/" in orcid:
                    last = orcid.rsplit("/", 1)[-1]
                    clean = re.sub(r"[^\dX-]", "", last)
                orcid = clean if re.match(r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$", clean) else None

            authors.append(ArticleAuthor(
                full_name=name,
                institution=inst,
                orcid=orcid,
            ))

        return authors

    def _extract_keywords_split(
        self, soup: BeautifulSoup
    ) -> tuple[list[str], list[str], list[str]]:
        """Anahtar kelimeleri TR/EN olarak ayırmaya çalışır.

        DergiPark'ta tek citation_keywords meta tag'i var (birincil dil).
        TR/EN ayrımı için sayfa içi <a> tag'leri kullanılabilir
        (search query parametrelerinde anahtar kelime linkleri var).

        Strateji:
        - Birincil: citation_keywords (tek liste)
        - Yedek: HTML içindeki "Anahtar Kelimeler" / "Keywords" bölümleri
        """
        # Birincil dil keywords
        primary = self._split_keywords(
            self._get_meta(soup, "citation_keywords")
        )

        # Sayfa içi TR/EN ayrımı için başlıkları ara
        keywords_tr: list[str] = []
        keywords_en: list[str] = []

        # "Anahtar Kelimeler" başlığı altındaki linkler
        for header in soup.find_all(["h2", "h3"]):
            text = header.get_text(strip=True).lower()
            if text in {"anahtar kelimeler", "anahtar sözcükler"}:
                # Sonraki ul/ol veya div'den linkleri topla
                container = header.find_next_sibling()
                while container:
                    if container.name in ["h2", "h3"]:
                        break
                    if container.name in ["ul", "ol", "div"]:
                        for a in container.find_all("a"):
                            kw = a.get_text(strip=True)
                            if kw and kw not in keywords_tr:
                                keywords_tr.append(kw)
                        break
                    container = container.find_next_sibling()
            elif text == "keywords":
                container = header.find_next_sibling()
                while container:
                    if container.name in ["h2", "h3"]:
                        break
                    if container.name in ["ul", "ol", "div"]:
                        for a in container.find_all("a"):
                            kw = a.get_text(strip=True)
                            if kw and kw not in keywords_en:
                                keywords_en.append(kw)
                        break
                    container = container.find_next_sibling()

        return primary, keywords_tr, keywords_en

    def _extract_abstracts(
        self, soup: BeautifulSoup
    ) -> tuple[Optional[str], Optional[str]]:
        """TR ve EN özetleri sayfa içinden çıkarır.

        DergiPark yapısı:
            <h2>Abstract</h2>
            <p>İngilizce özet...</p>
            <h2>Öz</h2>
            <p>Türkçe özet...</p>
        """
        abstract_tr: Optional[str] = None
        abstract_en: Optional[str] = None

        for header in soup.find_all(["h2", "h3"]):
            header_text = header.get_text(strip=True).lower()
            content_parts: list[str] = []
            sibling = header.find_next_sibling()
            while sibling and sibling.name not in ["h2", "h3"]:
                if sibling.name in ["p", "div"]:
                    text = sibling.get_text(separator=" ", strip=True)
                    if text:
                        content_parts.append(text)
                sibling = sibling.find_next_sibling()

            content = " ".join(content_parts).strip()
            if not content:
                continue

            if header_text == "abstract" and abstract_en is None:
                abstract_en = content
            elif header_text == "öz" and abstract_tr is None:
                abstract_tr = content

        return abstract_tr, abstract_en

    def _extract_titles(
        self,
        soup: BeautifulSoup,
        primary_lang: Optional[str],
    ) -> tuple[Optional[str], Optional[str], Optional[str]]:
        """Birincil + TR + EN başlıkları çıkarır.

        Returns:
            (primary_title, title_tr, title_en)
        """
        primary = self._get_meta(soup, "citation_title")

        # H1 = birincil dil başlığı, H2 (ikinci) = çeviri başlığı
        title_tr: Optional[str] = None
        title_en: Optional[str] = None

        h1 = soup.find("h1")
        if h1:
            h1_text = h1.get_text(strip=True)
            if primary_lang == "tr":
                title_tr = h1_text or primary
            else:
                title_en = h1_text or primary

        # Sayfada "Abstract" ve "Öz" başlıklarından önceki h2 = çeviri
        # başlığı olabilir
        for h2 in soup.find_all("h2"):
            h2_text = h2.get_text(strip=True)
            # "Abstract", "Öz", "Keywords" gibi başlıkları atla
            if h2_text.lower() in {
                "abstract", "öz", "keywords", "anahtar kelimeler",
                "kaynakça", "references", "ayrıntılar", "kaynak göster",
                "cited by", "cite this", "paylaş",
            }:
                continue
            # İlk uzun başlık
            if len(h2_text) > 15:
                if primary_lang == "tr" and title_en is None:
                    title_en = h2_text
                elif primary_lang != "tr" and title_tr is None:
                    title_tr = h2_text
                break

        return primary, title_tr, title_en

    def _extract_license(
        self, soup: BeautifulSoup
    ) -> tuple[Optional[str], Optional[str]]:
        """Lisans bilgisini sayfa altından çıkarır.

        DergiPark çoğunlukla CC BY-NC 4.0 kullanır, sayfanın altında
        Creative Commons linki vardır.
        """
        license_url: Optional[str] = None
        license_name: Optional[str] = None

        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "creativecommons.org/licenses/" in href:
                license_url = href
                # URL'den lisans adını çıkar
                # Örn: creativecommons.org/licenses/by-nc/4.0/
                match = re.search(
                    r"licenses/([a-z\-]+)/(\d+\.\d+)",
                    href,
                )
                if match:
                    license_code = match.group(1).upper()
                    version = match.group(2)
                    license_name = f"CC {license_code} {version}"
                break

        return license_name, license_url

    def _extract_cited_by(
        self, soup: BeautifulSoup
    ) -> tuple[Optional[int], list[str]]:
        """Crossref atıf sayısını ve atıf yapan DOI'leri çıkarır."""
        # Atıf sayısı: "Atıf Sayısı 2" formatında
        full_text = soup.get_text(separator=" ")
        match = re.search(r"Atıf Sayısı\s*[:\s]*(\d+)", full_text)
        cited_count = int(match.group(1)) if match else None

        # "Cited By" bölümünden DOI'leri topla
        cited_dois: list[str] = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            doi_match = re.search(r"doi\.org/(10\.\d+/[^\s\"<>]+)", href)
            if doi_match:
                doi = doi_match.group(1)
                if doi not in cited_dois:
                    cited_dois.append(doi)

        return cited_count, cited_dois

    def _extract_dates_from_html(self, soup: BeautifulSoup) -> dict[str, Optional[str]]:
        """Sayfa içinden ek tarihleri çıkarır (erken görünüm, kabul, gönderme)."""
        dates: dict[str, Optional[str]] = {
            "early_view": None,
            "submission": None,
            "acceptance": None,
        }

        # Türkçe ay isimleri → numara
        tr_months = {
            "ocak": "01", "şubat": "02", "mart": "03", "nisan": "04",
            "mayıs": "05", "haziran": "06", "temmuz": "07",
            "ağustos": "08", "eylül": "09", "ekim": "10",
            "kasım": "11", "aralık": "12",
        }

        def parse_tr_date(text: str) -> Optional[str]:
            """'15 Mayıs 2024' → '2024-05-15'"""
            text = text.strip().lower()
            match = re.match(
                r"(\d{1,2})\s+([a-zçşığüö]+)\s+(\d{4})",
                text,
            )
            if not match:
                return None
            day, month_name, year = match.groups()
            month = tr_months.get(month_name)
            if not month:
                return None
            return f"{year}-{month}-{int(day):02d}"

        # Sayfada "Erken Görünüm Tarihi", "Gönderilme Tarihi", "Kabul Tarihi"
        for header in soup.find_all(["h3", "h4"]):
            text = header.get_text(strip=True).lower()
            sibling = header.find_next_sibling()
            if not sibling:
                continue
            value_text = sibling.get_text(separator=" ", strip=True)

            if "erken görünüm" in text:
                dates["early_view"] = parse_tr_date(value_text)
            elif "gönderilme" in text:
                dates["submission"] = parse_tr_date(value_text)
            elif "kabul" in text:
                dates["acceptance"] = parse_tr_date(value_text)

        return dates

    def fetch(
        self,
        journal_slug: str,
        article_id: str | int,
    ) -> tuple[Optional[ArticleMetadata], FetchResult]:
        """Tek bir DergiPark makalesini fetch edip parse eder.

        Args:
            journal_slug: URL'deki dergi slug'ı (örn: "akufemubid")
            article_id: DergiPark makale ID'si

        Returns:
            (metadata, fetch_result) — fetch başarısızsa metadata=None
        """
        url = f"{self.BASE_URL}/tr/pub/{journal_slug}/article/{article_id}"
        result = self.client.fetch(url)

        if not result.success or result.text is None:
            logger.warning(
                f"Makale {journal_slug}/{article_id} fetch edilemedi: "
                f"{result.error}"
            )
            return None, result

        soup = BeautifulSoup(result.text, "lxml")

        # Birincil metadata: citation_* meta tag'leri
        language = self._get_meta(soup, "citation_language")
        # Bazı dergiler "tr scheme=ISO639-1" formatı kullanır
        if language:
            language = language.split()[0]  # ilk parça

        # Başlıklar
        primary_title, title_tr, title_en = self._extract_titles(soup, language)

        # Yazarlar
        authors = self._extract_authors(soup)

        # Anahtar kelimeler (3 farklı kaynak)
        primary_kw, keywords_tr, keywords_en = self._extract_keywords_split(soup)

        # Özetler
        abstract_tr, abstract_en = self._extract_abstracts(soup)
        primary_abstract = self._get_meta(soup, "citation_abstract")
        if primary_abstract and not abstract_tr and language == "tr":
            abstract_tr = primary_abstract
        elif primary_abstract and not abstract_en and language == "en":
            abstract_en = primary_abstract

        # PDF URL'i — relatif olabilir, mutlak yap
        pdf_relative = self._get_meta(soup, "citation_pdf_url")
        pdf_full: Optional[str] = None
        if pdf_relative:
            if pdf_relative.startswith("http"):
                pdf_full = pdf_relative
            else:
                pdf_full = self.BASE_URL + pdf_relative

        # Lisans
        license_name, license_url = self._extract_license(soup)

        # Atıf bilgisi
        cited_count, cited_dois = self._extract_cited_by(soup)

        # Ek tarihler
        extra_dates = self._extract_dates_from_html(soup)

        # Kaynaklar (citation_reference çoklu)
        references = self._get_meta_all(soup, "citation_reference")

        # Konular (DC.Subject veya Dublin Core'dan yedek)
        subjects: list[str] = []
        dc_subjects = self._get_meta_all(soup, "DC.Subject")
        for s in dc_subjects:
            if s and s not in subjects:
                subjects.append(s)

        metadata = ArticleMetadata(
            article_id=str(article_id),
            journal_slug=journal_slug,
            source_url=result.url,
            doi=self._get_meta(soup, "citation_doi"),
            title=primary_title,
            title_tr=title_tr,
            title_en=title_en,
            authors=authors,
            journal_title=self._get_meta(soup, "citation_journal_title"),
            issn=self._get_meta(soup, "citation_issn"),
            volume=self._get_meta(soup, "citation_volume"),
            issue=self._get_meta(soup, "citation_issue"),
            first_page=self._get_meta(soup, "citation_firstpage"),
            last_page=self._get_meta(soup, "citation_lastpage"),
            publisher=self._get_meta(soup, "citation_publisher"),
            publication_date=self._get_meta(soup, "citation_publication_date"),
            early_view_date=extra_dates.get("early_view"),
            submission_date=extra_dates.get("submission"),
            acceptance_date=extra_dates.get("acceptance"),
            language=language,
            abstract=primary_abstract,
            abstract_tr=abstract_tr,
            abstract_en=abstract_en,
            keywords=primary_kw,
            keywords_tr=keywords_tr,
            keywords_en=keywords_en,
            pdf_url=pdf_relative,
            pdf_full_url=pdf_full,
            article_type=self._get_meta(soup, "citation_article_type"),
            subjects=subjects,
            license=license_name,
            license_url=license_url,
            references=references,
            cited_by_count=cited_count,
            cited_by_dois=cited_dois,
            fetched_at=result.fetched_at,
            content_hash=result.content_hash,
        )

        return metadata, result

    def fetch_from_url(
        self, url: str
    ) -> tuple[Optional[ArticleMetadata], FetchResult]:
        """Tam URL'den makale fetch eder (slug + id otomatik çıkarılır)."""
        match = re.search(
            r"dergipark\.org\.tr/(?:tr|en)/pub/([^/]+)/(?:issue/\d+/|article/)(\d+)",
            url,
        )
        if not match:
            from datetime import datetime, timezone
            return None, FetchResult(
                url=url,
                status_code=0,
                text=None,
                fetched_at=datetime.now(timezone.utc).isoformat(),
                content_hash=None,
                elapsed_ms=0,
                success=False,
                error=f"DergiPark makale URL pattern'ine uymuyor: {url}",
            )
        return self.fetch(match.group(1), match.group(2))
