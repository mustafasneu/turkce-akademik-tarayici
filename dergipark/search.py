"""
DergiPark — Arama

URL pattern: dergipark.org.tr/tr/search?q={kelime}&section=articles

DergiPark Gelişmiş Arama Operatörleri:
- OR (büyük harf): "yapay zeka OR makine öğrenmesi"
- +kelime: kelime şart ("yapay zeka +Türkçe")
- -kelime: kelime hariç ("yapay zeka -felsefe")
- kelime*: wildcard
- title:kelime: başlıkta ara
- author:isim: yazara göre filtrele
- institution:üni: kuruma göre filtrele
- "tam ifade": tam eşleşme

Halüsinasyon-Sıfır Prensibi:
- Arama sonuç listesi HTML'den parse edilir
- Her sonuç için article_id + journal_slug kanonik kimliklerdir
- Sayfada bulunmayan alanlar None döner
"""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from typing import Iterator, Optional
from urllib.parse import quote_plus, urlencode, urljoin

from bs4 import BeautifulSoup

from shared.http_client import (
    FetchResult,
    RespectfulHttpClient,
    get_default_client,
)

logger = logging.getLogger(__name__)


@dataclass
class DergiParkSearchFilters:
    """DergiPark arama filtreleri.

    Çoğu filtre query string operatörü olarak q içine yerleştirilir
    (DergiPark gelişmiş arama syntax'ı).
    """

    # Ana sorgu
    q: str

    # Bölüm: "articles" (makaleler), "journal" (dergiler)
    section: str = "articles"

    # Operatör tabanlı filtreler — q'ya eklenir
    title_contains: Optional[str] = None  # title:kelime
    author: Optional[str] = None  # author:isim
    institution: Optional[str] = None  # institution:üni
    exact_phrase: bool = False  # "..." şeklinde sar

    # Yıl aralığı (DergiPark URL'de doğrudan desteklemiyor — post-filtre)
    year_min: Optional[int] = None
    year_max: Optional[int] = None

    def build_query(self) -> str:
        """Operatörlerle birleştirilmiş gerçek sorgu metnini üretir."""
        parts: list[str] = []

        if self.exact_phrase:
            parts.append(f'"{self.q}"')
        else:
            parts.append(self.q)

        if self.title_contains:
            parts.append(f"title:{self.title_contains}")

        if self.author:
            # Yazar adında boşluk varsa tırnak içinde
            if " " in self.author:
                parts.append(f'author:"{self.author}"')
            else:
                parts.append(f"author:{self.author}")

        if self.institution:
            if " " in self.institution:
                parts.append(f'institution:"{self.institution}"')
            else:
                parts.append(f"institution:{self.institution}")

        return " ".join(parts)

    def to_url(self, base: str = "https://dergipark.org.tr") -> str:
        """Tam arama URL'i üretir."""
        params = {
            "q": self.build_query(),
            "section": self.section,
        }
        return f"{base}/tr/search?{urlencode(params)}"


@dataclass
class DergiParkSearchResult:
    """Bir arama sonucu satırı.

    Halüsinasyon-Sıfır: Bulunmayan alanlar None döner.
    """

    article_id: str
    journal_slug: str
    source_url: str

    title: Optional[str] = None
    authors: list[str] = field(default_factory=list)
    journal_title: Optional[str] = None
    publication_year: Optional[int] = None
    volume: Optional[str] = None
    issue: Optional[str] = None
    abstract_snippet: Optional[str] = None  # Kısa özet (varsa)
    doi: Optional[str] = None
    article_type: Optional[str] = None  # Araştırma/Derleme

    # Audit
    fetched_at: Optional[str] = None
    page_number: Optional[int] = None
    page_url: Optional[str] = None

    # Verinin hangi kaynaktan geldigi: "dergipark-html" | "openalex"
    # Atif uretmeden once openalex kaynakli kayitlar DergiPark'in kendisinden
    # dogrulanmalidir (article_metadata / citation_fetch).
    backend: str = "dergipark-html"

    def to_dict(self) -> dict:
        return asdict(self)


class DergiParkSearch:
    """DergiPark'ta arama yapar.

    Kullanım:
        search = DergiParkSearch()
        filters = DergiParkSearchFilters(
            q="duygu analizi",
            year_min=2020,
        )
        results = list(search.search_all(filters, max_results=100))
    """

    BASE_URL = "https://dergipark.org.tr"

    def __init__(
        self,
        client: Optional[RespectfulHttpClient] = None,
        max_pages: int = 50,
        backend: str = "auto",
    ):
        """
        Args:
            backend: "auto"  — once DergiPark HTML'i denenir, engelliyse
                                 OpenAlex'e dusulur (varsayilan)
                     "html"  — yalnizca DergiPark HTML (su an robots.txt
                                 tarafindan engelli; bos sonuc doner)
                     "openalex" — dogrudan OpenAlex API
        """
        self.client = client or get_default_client()
        self.max_pages = max_pages
        self.backend = backend

    @staticmethod
    def _extract_article_url(href: str) -> Optional[tuple[str, str]]:
        """Makale linkinden (journal_slug, article_id) çıkarır.

        URL pattern'leri:
        - /tr/pub/{slug}/article/{id}
        - /tr/pub/{slug}/issue/{issue_id}/{article_id}
        - /en/pub/{slug}/article/{id}

        Returns:
            (slug, article_id) veya None
        """
        # /article/{id} pattern
        match = re.search(
            r"/(?:tr|en)/pub/([^/]+)/article/(\d+)",
            href,
        )
        if match:
            return match.group(1), match.group(2)

        # /issue/{issue_id}/{article_id} pattern
        match = re.search(
            r"/(?:tr|en)/pub/([^/]+)/issue/\d+/(\d+)",
            href,
        )
        if match:
            return match.group(1), match.group(2)

        return None

    @staticmethod
    def _extract_total_count(soup: BeautifulSoup) -> Optional[int]:
        """Sayfanın başındaki toplam sonuç sayısını çıkarır.

        DergiPark'ta tipik format: "X sonuç bulundu" veya "X results found"
        """
        full_text = soup.get_text(separator=" ")
        # Türkçe
        match = re.search(r"([\d\.,]+)\s+sonuç\s+bulundu", full_text, re.IGNORECASE)
        if match:
            num_str = match.group(1).replace(".", "").replace(",", "")
            try:
                return int(num_str)
            except ValueError:
                pass
        # İngilizce
        match = re.search(r"([\d\.,]+)\s+results?\s+found", full_text, re.IGNORECASE)
        if match:
            num_str = match.group(1).replace(".", "").replace(",", "")
            try:
                return int(num_str)
            except ValueError:
                pass
        return None

    def _parse_search_result_item(
        self,
        container,
        page_url: str,
        page_number: int,
        fetched_at: str,
    ) -> Optional[DergiParkSearchResult]:
        """Tek bir arama sonucu satırını parse eder.

        DergiPark sonuç container'ları farklı dergiler için farklı
        görünebilir, ama temel alanlar tutarlı:
        - Makale başlığı (link)
        - Yazarlar
        - Dergi adı, yıl, cilt, sayı
        - Özet snippet'i
        """
        # 1) Makale URL'i ve ID'leri
        article_link = None
        article_id: Optional[str] = None
        journal_slug: Optional[str] = None

        for a in container.find_all("a", href=True):
            parsed = self._extract_article_url(a["href"])
            if parsed:
                journal_slug, article_id = parsed
                article_link = a
                break

        if not article_id or not journal_slug:
            return None

        # 2) Başlık — link metni
        title = article_link.get_text(strip=True) if article_link else None

        # 3) Tüm metni topla
        full_text = container.get_text(separator=" | ", strip=True)
        text_segments = [
            s.strip() for s in full_text.split("|") if s.strip()
        ]

        # 4) Yazarlar — DergiPark'ta tipik olarak başlığın altında
        # "Yazar1, Yazar2" formatında
        authors: list[str] = []

        # Yazarlar genellikle <a> linki içinde, /pub/@kullaniciadi yapısında
        for a in container.find_all("a", href=True):
            href = a["href"]
            if "/pub/@" in href:
                name = a.get_text(strip=True)
                if name and name not in authors:
                    authors.append(name)

        # 5) Dergi adı — /tr/pub/{slug} linkinden (article olmadan)
        journal_title: Optional[str] = None
        for a in container.find_all("a", href=True):
            href = a["href"]
            # Sadece dergi linki: /tr/pub/{slug} (article veya issue içermez)
            match = re.search(
                r"/(?:tr|en)/pub/([^/]+)/?$",
                href.rstrip("/") + "/",
            )
            if match and match.group(1) == journal_slug:
                journal_title = a.get_text(strip=True) or None
                break

        # 6) Yıl, cilt, sayı, makale türü — heuristic
        publication_year: Optional[int] = None
        volume: Optional[str] = None
        issue: Optional[str] = None
        article_type: Optional[str] = None

        # Yıl: 4 haneli (1900-2099)
        for seg in text_segments:
            year_match = re.search(r"\b(19\d{2}|20\d{2})\b", seg)
            if year_match and publication_year is None:
                publication_year = int(year_match.group(1))

            # Cilt: "Cilt: 24" veya "Vol: 24"
            vol_match = re.search(
                r"(?:Cilt|Vol\.?|Volume)[:\s]+(\d+)", seg, re.IGNORECASE
            )
            if vol_match and volume is None:
                volume = vol_match.group(1)

            # Sayı: "Sayı: 6" veya "Issue: 6" veya "No: 6"
            issue_match = re.search(
                r"(?:Sayı|Issue|No\.?)[:\s]+(\d+)", seg, re.IGNORECASE
            )
            if issue_match and issue is None:
                issue = issue_match.group(1)

            # Makale türü
            if article_type is None:
                if "araştırma makalesi" in seg.lower():
                    article_type = "Araştırma Makalesi"
                elif "derleme" in seg.lower() and len(seg) < 30:
                    article_type = "Derleme"
                elif "olgu sunumu" in seg.lower():
                    article_type = "Olgu Sunumu"

        # 7) DOI
        doi: Optional[str] = None
        doi_match = re.search(
            r"\b(10\.\d{4,9}/[^\s\"<>]+)",
            full_text,
        )
        if doi_match:
            doi = doi_match.group(1).rstrip(".,;")

        # 8) Özet snippet'i (varsa) — uzun bir text segment olabilir
        abstract_snippet: Optional[str] = None
        for seg in text_segments:
            if len(seg) > 100 and seg != title:  # uzun metin = özet
                abstract_snippet = seg[:500]  # ilk 500 karakter
                break

        return DergiParkSearchResult(
            article_id=article_id,
            journal_slug=journal_slug,
            source_url=urljoin(
                self.BASE_URL,
                f"/tr/pub/{journal_slug}/article/{article_id}",
            ),
            title=title,
            authors=authors,
            journal_title=journal_title,
            publication_year=publication_year,
            volume=volume,
            issue=issue,
            abstract_snippet=abstract_snippet,
            doi=doi,
            article_type=article_type,
            fetched_at=fetched_at,
            page_number=page_number,
            page_url=page_url,
        )

    def _parse_search_page(
        self,
        html: str,
        page_url: str,
        page_number: int,
        fetched_at: str,
    ) -> tuple[list[DergiParkSearchResult], Optional[int], Optional[str]]:
        """Tek bir arama sonuç sayfasını parse eder.

        Returns:
            (results, total_count, next_page_url)
        """
        soup = BeautifulSoup(html, "lxml")
        results: list[DergiParkSearchResult] = []
        total = self._extract_total_count(soup)

        # Sonuç container'larını bul: makale URL'i içeren her item
        # DergiPark farklı CSS class'ları kullanabilir, bu yüzden
        # makale URL pattern'ine göre ayrıştırıyoruz.
        # Mantık: her makale linki bir parent container içinde
        seen_articles: set[tuple[str, str]] = set()

        for a in soup.find_all("a", href=True):
            parsed = self._extract_article_url(a["href"])
            if not parsed:
                continue

            key = parsed
            if key in seen_articles:
                continue
            seen_articles.add(key)

            # Bu link için en yakın container'ı bul
            # (li, article, div.search-result, vb.)
            container = a
            for _ in range(5):  # 5 seviye yukarı çık
                if container.parent is None:
                    break
                container = container.parent
                if container.name in ["li", "article"]:
                    break
                # CSS class adı search-result, item, result içerirse
                classes = container.get("class") or []
                if any(
                    "search" in c.lower() or "result" in c.lower() or "item" in c.lower()
                    for c in classes
                ):
                    break

            result = self._parse_search_result_item(
                container, page_url, page_number, fetched_at
            )
            if result:
                results.append(result)

        # Sonraki sayfa linki
        next_url: Optional[str] = None
        for a in soup.find_all("a", href=True):
            text = a.get_text(strip=True).lower()
            if text in {"sonraki", "next", "›", "→"}:
                href = a["href"]
                next_url = urljoin(self.BASE_URL, href)
                break
            # rel="next" attribute
            rel = a.get("rel") or []
            if "next" in rel:
                next_url = urljoin(self.BASE_URL, a["href"])
                break

        return results, total, next_url

    def search_page(
        self,
        filters: DergiParkSearchFilters,
        page: int = 1,
    ) -> tuple[list[DergiParkSearchResult], Optional[int], Optional[str], FetchResult]:
        """Tek bir arama sayfasını fetch edip parse eder."""
        params = {
            "q": filters.build_query(),
            "section": filters.section,
        }
        if page > 1:
            params["page"] = str(page)

        url = f"{self.BASE_URL}/tr/search?{urlencode(params)}"
        result = self.client.fetch(url)

        if not result.success or result.text is None:
            logger.warning(
                f"DergiPark arama sayfası fetch edilemedi: {result.error}"
            )
            return [], None, None, result

        results, total, next_url = self._parse_search_page(
            result.text, result.url, page, result.fetched_at or ""
        )

        # Yıl filtresi (post-filtre)
        if filters.year_min is not None or filters.year_max is not None:
            filtered = []
            for r in results:
                if r.publication_year is None:
                    continue
                if (
                    filters.year_min is not None
                    and r.publication_year < filters.year_min
                ):
                    continue
                if (
                    filters.year_max is not None
                    and r.publication_year > filters.year_max
                ):
                    continue
                filtered.append(r)
            results = filtered

        return results, total, next_url, result

    def search_all(
        self,
        filters: DergiParkSearchFilters,
        max_results: Optional[int] = None,
    ) -> Iterator[DergiParkSearchResult]:
        """Tüm sayfaları gezer, sonuçları yield eder.

        Args:
            filters: Arama filtreleri
            max_results: Maksimum sonuç sayısı

        Yields:
            DergiParkSearchResult — her sonuç ayrı ayrı
        """
        if self.backend == "openalex":
            yield from self._search_via_openalex(filters, max_results)
            return

        yielded = 0
        page = 1

        while page <= self.max_pages:
            results, total, next_url, fetch_result = self.search_page(filters, page)

            # DergiPark arama yolu robots.txt ile engelli ve dogrulama
            # duvarinin arkasinda. Sessizce "0 sonuc" donmek yerine izinli
            # arka uca gec (backend="html" ile bu davranis kapatilabilir).
            if not fetch_result.success and page == 1 and self.backend == "auto":
                logger.info(
                    "DergiPark HTML aramasi kullanilamiyor (%s) — "
                    "OpenAlex arka ucuna geciliyor.",
                    fetch_result.error,
                )
                yield from self._search_via_openalex(filters, max_results)
                return

            if not results:
                break

            for r in results:
                yield r
                yielded += 1
                if max_results is not None and yielded >= max_results:
                    return

            if not next_url:
                break

            page += 1

        if page > self.max_pages:
            logger.warning(
                f"DergiPark max_pages limiti ({self.max_pages}) aşıldı."
            )

    def _search_via_openalex(
        self,
        filters: DergiParkSearchFilters,
        max_results: Optional[int] = None,
    ) -> Iterator[DergiParkSearchResult]:
        """OpenAlex arka ucuna delege eder (bkz. dergipark/openalex_search.py)."""
        from dergipark.openalex_search import OpenAlexDergiParkSearch

        backend = OpenAlexDergiParkSearch(
            client=self.client,
            max_pages=self.max_pages,
        )
        yield from backend.search_all(filters, max_results=max_results)
