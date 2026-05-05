"""Türkçe Akademik Tarayıcı — Tezara modülü.

Tezara (tezara.org), YÖK Ulusal Tez Merkezi'nin temizlenmiş ve
filtrelenebilir alternatifidir. Bu modül Tezara'dan halüsinasyon-sıfır
prensibiyle metaveri çeker.

Modüller:
- search: Tezara'da gelişmiş filtreli arama
- thesis_detail: Tek tez detay sayfası parse
- pdf_download: İzinli tezler için PDF indirme (YÖK üzerinden)
"""

from .search import TezaraSearch, TezaraSearchFilters, TezaraSearchResult
from .thesis_detail import TezaraThesisDetail, ThesisMetadata
from .pdf_download import TezaraPdfDownloader

__all__ = [
    "TezaraSearch",
    "TezaraSearchFilters",
    "TezaraSearchResult",
    "TezaraThesisDetail",
    "ThesisMetadata",
    "TezaraPdfDownloader",
]
