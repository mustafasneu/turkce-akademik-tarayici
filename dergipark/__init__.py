"""Türkçe Akademik Tarayıcı — DergiPark modülü.

DergiPark (dergipark.org.tr), Türkiye akademik dergi platformu, ULAKBIM
altyapısı, Google Scholar uyumlu metadata sunar. Bu modül DergiPark'tan
halüsinasyon-sıfır prensibiyle metaveri çeker.

Modüller:
- search: DergiPark'ta arama
- article_metadata: Tek makale metaveri parse (citation_* meta tag)
- citation_fetch: Resmi BibTeX/RIS endpoint'leri (halüsinasyon imkansız)
- pdf_download: CC BY-NC açık erişim makaleler için PDF indirme
"""

from .article_metadata import (
    DergiParkArticle,
    ArticleMetadata,
    ArticleAuthor,
)
from .citation_fetch import DergiParkCitationFetcher
from .search import DergiParkSearch, DergiParkSearchResult
from .pdf_download import DergiParkPdfDownloader

__all__ = [
    "DergiParkArticle",
    "ArticleMetadata",
    "ArticleAuthor",
    "DergiParkCitationFetcher",
    "DergiParkSearch",
    "DergiParkSearchResult",
    "DergiParkPdfDownloader",
]
