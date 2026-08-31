"""
DergiPark — Anahtar Kelime Araması (OpenAlex arka ucu)

NEDEN BU MODÜL VAR
------------------
DergiPark'ın kendi arama sayfası (`/tr/search`) iki nedenle kullanılamaz:

1. `https://dergipark.org.tr/robots.txt` (kontrol: 2026-08-31) `/search`,
   `/tr/search` ve `/en/search` yollarını **tüm** user-agent'lara kapatıyor.
2. Arama isteği "gerçek kişi olduğunuzu doğrulayınız" sayfasına yönleniyor;
   HTTP 200 döndüğü için naif bir scraper bunu sessizce "0 sonuç" sanır.

Bu modül duvarı aşmaya çalışmaz. Bunun yerine OpenAlex REST API'sini
(https://api.openalex.org — kayıt/anahtar gerektirmez, makine erişimi için
tasarlanmıştır) sorgular ve yalnızca **DergiPark'ta barınan** kayıtları döner.
Her sonuç DergiPark'ın kanonik `journal_slug` + `article_id` çiftine indirgenir,
böylece `article_metadata.py` ve `citation_fetch.py` değişmeden çalışır.

HALÜSİNASYON-SIFIR
------------------
Tüm alanlar OpenAlex API yanıtından gelir. LLM hafızasından hiçbir yazar/yıl/
başlık/DOI üretilmez. Yanıtta olmayan alan `None` döner. Her sonuç `backend`
alanında verinin nereden geldiğini taşır ("openalex"), böylece atıf üretilirken
kaynağın DergiPark HTML'i mi API mi olduğu denetlenebilir.

DİKKAT: OpenAlex bir **indeks**tir. Metaveri DergiPark'tan gecikmeli
senkronize olabilir. Atıf üretmeden önce sonucu `article_metadata.fetch_from_url`
veya `citation_fetch.fetch_bibtex` ile DergiPark'ın kendisinden doğrulayın —
bu iki yol robots.txt kapsamı dışındadır ve çalışır durumdadır.

KULLANIM
--------
    from dergipark.openalex_search import OpenAlexDergiParkSearch
    from dergipark.search import DergiParkSearchFilters

    search = OpenAlexDergiParkSearch()
    filters = DergiParkSearchFilters(q="duygu analizi", year_min=2020)
    for r in search.search_all(filters, max_results=50):
        print(r.title, r.source_url)

Nezaket havuzu için (opsiyonel, önerilir):
    export OPENALEX_MAILTO="siz@ornek.edu.tr"
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Iterator, Optional
from urllib.parse import urlencode

from shared.http_client import RespectfulHttpClient, get_default_client

logger = logging.getLogger(__name__)

OPENALEX_BASE = "https://api.openalex.org/works"
DERGIPARK_BASE = "https://dergipark.org.tr"

# DergiPark makale URL kalıpları. Eski dergipark.gov.tr adresleri
# /pub/ öneki taşımaz, bu yüzden iki ayrı desen gerekiyor.
_URL_PATTERNS = [
    # https://dergipark.org.tr/tr/pub/{slug}/issue/{issue}/{article_id}
    re.compile(r"dergipark\.(?:org\.tr|gov\.tr)/(?:tr/|en/)?pub/([^/]+)/issue/\d+/(\d+)"),
    # https://dergipark.org.tr/tr/pub/{slug}/article/{article_id}
    re.compile(r"dergipark\.(?:org\.tr|gov\.tr)/(?:tr/|en/)?pub/([^/]+)/article/(\d+)"),
    # http://dergipark.gov.tr/{slug}/issue/{issue}/{article_id}  (eski, /pub yok)
    re.compile(r"dergipark\.gov\.tr/([^/]+)/issue/\d+/(\d+)"),
    # http://dergipark.gov.tr/{slug}/article/{article_id}        (eski, /pub yok)
    re.compile(r"dergipark\.gov\.tr/([^/]+)/article/(\d+)"),
]


def extract_dergipark_ids(url: str) -> Optional[tuple[str, str]]:
    """Bir DergiPark URL'inden (journal_slug, article_id) çıkarır.

    Eski `dergipark.gov.tr` adresleri de tanınır ve güncel şemaya
    normalize edilir. DergiPark URL'i değilse None döner.
    """
    if not url:
        return None
    for pattern in _URL_PATTERNS:
        match = pattern.search(url)
        if match:
            return match.group(1), match.group(2)
    return None


def reconstruct_abstract(inverted_index: Optional[dict]) -> Optional[str]:
    """OpenAlex'in ters indeksli özetini düz metne çevirir.

    OpenAlex özeti {kelime: [pozisyonlar]} biçiminde saklar. Burada
    hiçbir kelime uydurulmaz — yalnızca gelen indeks yeniden sıralanır.
    """
    if not inverted_index:
        return None
    positions: list[tuple[int, str]] = []
    for word, idxs in inverted_index.items():
        for i in idxs:
            positions.append((i, word))
    if not positions:
        return None
    positions.sort()
    return " ".join(word for _, word in positions)


class OpenAlexDergiParkSearch:
    """OpenAlex üzerinden DergiPark makalelerinde anahtar kelime araması.

    Args:
        client: Paylaşılan HTTP istemcisi (rate limit + audit hash için).
        language: OpenAlex dil filtresi, ör. "tr". None ise dil kısıtı yok
            (DergiPark'taki İngilizce makaleler de gelir).
        per_page: OpenAlex sayfa boyutu (maks. 200).
        max_pages: Güvenlik sınırı — bu kadar sayfadan fazlası taranmaz.
    """

    def __init__(
        self,
        client: Optional[RespectfulHttpClient] = None,
        language: Optional[str] = None,
        per_page: int = 100,
        max_pages: int = 50,
    ):
        self.client = client or get_default_client()
        self.language = language
        self.per_page = min(per_page, 200)
        self.max_pages = max_pages
        self.mailto = os.environ.get("OPENALEX_MAILTO") or None

    def _build_params(self, filters, cursor: str) -> dict:
        """DergiParkSearchFilters'ı OpenAlex sorgu parametrelerine çevirir."""
        search_terms = f'"{filters.q}"' if filters.exact_phrase else filters.q

        api_filters: list[str] = []
        if self.language:
            api_filters.append(f"language:{self.language}")
        if filters.year_min is not None:
            api_filters.append(f"from_publication_date:{filters.year_min}-01-01")
        if filters.year_max is not None:
            api_filters.append(f"to_publication_date:{filters.year_max}-12-31")
        if filters.title_contains:
            api_filters.append(f"title.search:{filters.title_contains}")
        if filters.author:
            api_filters.append(f"raw_author_name.search:{filters.author}")
        if filters.institution:
            api_filters.append(f"institutions.display_name.search:{filters.institution}")

        params = {
            "search": search_terms,
            "per-page": str(self.per_page),
            "cursor": cursor,
        }
        if api_filters:
            params["filter"] = ",".join(api_filters)
        if self.mailto:
            params["mailto"] = self.mailto
        return params

    def _to_result(self, work: dict, fetched_at: str, page_number: int, page_url: str):
        """Bir OpenAlex kaydını DergiParkSearchResult'a çevirir.

        DergiPark'ta barınmayan kayıtlar için None döner.
        """
        # Geç import: search.py bu modülü import ederse döngü olmasın
        from dergipark.search import DergiParkSearchResult

        # DergiPark landing page'i olan konumu bul
        ids = None
        for location in work.get("locations") or []:
            ids = extract_dergipark_ids(location.get("landing_page_url") or "")
            if ids:
                break
        if not ids:
            ids = extract_dergipark_ids((work.get("doi") or ""))
        if not ids:
            return None

        journal_slug, article_id = ids

        authors = [
            (a.get("author") or {}).get("display_name")
            for a in (work.get("authorships") or [])
        ]
        authors = [a for a in authors if a]

        source = (work.get("primary_location") or {}).get("source") or {}
        biblio = work.get("biblio") or {}

        doi = work.get("doi")
        if doi and doi.startswith("https://doi.org/"):
            doi = doi[len("https://doi.org/"):]

        abstract = reconstruct_abstract(work.get("abstract_inverted_index"))

        return DergiParkSearchResult(
            article_id=article_id,
            journal_slug=journal_slug,
            source_url=f"{DERGIPARK_BASE}/tr/pub/{journal_slug}/article/{article_id}",
            title=work.get("title") or work.get("display_name"),
            authors=authors,
            journal_title=source.get("display_name"),
            publication_year=work.get("publication_year"),
            volume=biblio.get("volume"),
            issue=biblio.get("issue"),
            abstract_snippet=abstract[:500] if abstract else None,
            doi=doi,
            article_type=work.get("type"),
            fetched_at=fetched_at,
            page_number=page_number,
            page_url=page_url,
            backend="openalex",
        )

    def search_all(self, filters, max_results: Optional[int] = None) -> Iterator:
        """Sonuçları tek tek yield eder.

        Yalnızca DergiPark'ta barınan kayıtlar dönülür; OpenAlex'ten gelen
        diğer yayıncıların kayıtları elenir.
        """
        cursor = "*"
        yielded = 0
        page_number = 0

        while page_number < self.max_pages:
            page_number += 1
            params = self._build_params(filters, cursor)
            url = f"{OPENALEX_BASE}?{urlencode(params)}"

            result = self.client.fetch(url)
            if not result.success or not result.text:
                logger.warning(f"OpenAlex isteği başarısız: {result.error}")
                return

            try:
                payload = json.loads(result.text)
            except json.JSONDecodeError as e:
                logger.warning(f"OpenAlex yanıtı JSON değil: {e}")
                return

            works = payload.get("results") or []
            if not works:
                return

            for work in works:
                item = self._to_result(
                    work, result.fetched_at or "", page_number, result.url
                )
                if item is None:
                    continue  # DergiPark'ta barınmıyor
                yield item
                yielded += 1
                if max_results is not None and yielded >= max_results:
                    return

            cursor = (payload.get("meta") or {}).get("next_cursor")
            if not cursor:
                return

    def search(self, query: str, max_results: int = 50, **kwargs) -> list:
        """Kısayol: metin sorgusuyla arama yapıp liste döner."""
        from dergipark.search import DergiParkSearchFilters

        filters = DergiParkSearchFilters(q=query, **kwargs)
        return list(self.search_all(filters, max_results=max_results))
