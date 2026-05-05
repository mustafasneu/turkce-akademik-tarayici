"""
DergiPark — Resmi Atıf Export (BibTeX / RIS)

DergiPark, her makale için resmi atıf export endpoint'leri sunar:
- BibTeX: /tr/download/article-cite-file/{id}/type/2
- RIS:    /tr/download/article-cite-file/{id}/type/6

Halüsinasyon-Sıfır Garanti:
Bu modül atıf üretmez. Sadece DergiPark'ın resmi endpoint'inden hazır
atıf dosyasını fetch eder ve olduğu gibi döner. Yazar/yıl/dergi/DOI
hepsi DergiPark'ın kendi veritabanından gelir. LLM müdahalesi yoktur.

Kullanım:
    fetcher = DergiParkCitationFetcher()
    bibtex_text = fetcher.fetch_bibtex("1484569")
    ris_text = fetcher.fetch_ris("1484569")
    fetcher.save_bibtex("1484569", "./output/citation.bib")
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from shared.http_client import (
    FetchResult,
    RespectfulHttpClient,
    get_default_client,
)

logger = logging.getLogger(__name__)


# DergiPark'ın atıf export tip kodları
CITATION_TYPE_BIBTEX = 2
CITATION_TYPE_RIS = 6


@dataclass
class CitationFetchResult:
    """Bir atıf export işleminin sonucu."""

    article_id: str
    format: str  # "bibtex" | "ris"
    source_url: str
    text: Optional[str]
    fetched_at: Optional[str]
    content_hash: Optional[str]
    success: bool
    error: Optional[str] = None


class DergiParkCitationFetcher:
    """DergiPark'ın resmi atıf export endpoint'lerini kullanır.

    Bu sınıf KENDİ BibTeX/RIS üretmez. Sadece DergiPark'tan gelen
    hazır metni passthrough eder. Halüsinasyon riski sıfır.
    """

    BASE_URL = "https://dergipark.org.tr"

    def __init__(self, client: Optional[RespectfulHttpClient] = None):
        self.client = client or get_default_client()

    def _build_url(self, article_id: str, citation_type: int) -> str:
        return f"{self.BASE_URL}/tr/download/article-cite-file/{article_id}/type/{citation_type}"

    def _fetch(
        self,
        article_id: str | int,
        citation_type: int,
        format_name: str,
    ) -> CitationFetchResult:
        """Belirli bir formatta atıf export'u fetch eder."""
        url = self._build_url(str(article_id), citation_type)
        result: FetchResult = self.client.fetch(url)

        if not result.success or result.text is None:
            return CitationFetchResult(
                article_id=str(article_id),
                format=format_name,
                source_url=url,
                text=None,
                fetched_at=result.fetched_at,
                content_hash=None,
                success=False,
                error=result.error or "Bilinmeyen hata",
            )

        # Sanity check: BibTeX en az '@' karakteri içermeli
        # RIS en az 'TY  -' içermeli (RIS başlangıç tag'i)
        text = result.text.strip()
        if format_name == "bibtex" and "@" not in text:
            return CitationFetchResult(
                article_id=str(article_id),
                format=format_name,
                source_url=url,
                text=None,
                fetched_at=result.fetched_at,
                content_hash=result.content_hash,
                success=False,
                error=(
                    "Beklenen BibTeX formatında değil "
                    "('@' işareti bulunamadı). DergiPark endpoint "
                    "değişmiş olabilir."
                ),
            )
        if format_name == "ris" and "TY  -" not in text and "TY -" not in text:
            return CitationFetchResult(
                article_id=str(article_id),
                format=format_name,
                source_url=url,
                text=None,
                fetched_at=result.fetched_at,
                content_hash=result.content_hash,
                success=False,
                error=(
                    "Beklenen RIS formatında değil "
                    "('TY  -' tag'i bulunamadı). DergiPark endpoint "
                    "değişmiş olabilir."
                ),
            )

        return CitationFetchResult(
            article_id=str(article_id),
            format=format_name,
            source_url=url,
            text=text,
            fetched_at=result.fetched_at,
            content_hash=result.content_hash,
            success=True,
        )

    def fetch_bibtex(
        self, article_id: str | int
    ) -> CitationFetchResult:
        """BibTeX atıf metnini DergiPark'tan fetch eder.

        Returns:
            CitationFetchResult — text alanında ham BibTeX
        """
        return self._fetch(article_id, CITATION_TYPE_BIBTEX, "bibtex")

    def fetch_ris(
        self, article_id: str | int
    ) -> CitationFetchResult:
        """RIS atıf metnini DergiPark'tan fetch eder.

        Returns:
            CitationFetchResult — text alanında ham RIS
        """
        return self._fetch(article_id, CITATION_TYPE_RIS, "ris")

    def save_bibtex(
        self,
        article_id: str | int,
        output_path: str | Path,
    ) -> CitationFetchResult:
        """BibTeX'i fetch edip dosyaya kaydeder."""
        result = self.fetch_bibtex(article_id)
        if result.success and result.text:
            path = Path(output_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(result.text, encoding="utf-8")
            logger.info(f"BibTeX kaydedildi: {path}")
        return result

    def save_ris(
        self,
        article_id: str | int,
        output_path: str | Path,
    ) -> CitationFetchResult:
        """RIS'i fetch edip dosyaya kaydeder."""
        result = self.fetch_ris(article_id)
        if result.success and result.text:
            path = Path(output_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(result.text, encoding="utf-8")
            logger.info(f"RIS kaydedildi: {path}")
        return result

    def fetch_batch_bibtex(
        self,
        article_ids: list[str | int],
        output_path: Optional[str | Path] = None,
    ) -> tuple[str, list[CitationFetchResult]]:
        """Birden fazla makale için BibTeX'leri toplar, tek dosyada
        birleştirir.

        Args:
            article_ids: DergiPark makale ID listesi
            output_path: Birleştirilmiş .bib dosyasının yazılacağı yol
                         (opsiyonel)

        Returns:
            (combined_bibtex_text, individual_results)
        """
        all_entries: list[str] = []
        results: list[CitationFetchResult] = []

        for i, aid in enumerate(article_ids, 1):
            logger.info(f"[{i}/{len(article_ids)}] BibTeX: {aid}")
            result = self.fetch_bibtex(aid)
            results.append(result)
            if result.success and result.text:
                all_entries.append(result.text.strip())

        combined = "\n\n".join(all_entries)

        if output_path and combined:
            path = Path(output_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(combined, encoding="utf-8")
            logger.info(
                f"Birleştirilmiş BibTeX kaydedildi: {path} "
                f"({len(all_entries)} kayıt)"
            )

        return combined, results

    def fetch_batch_ris(
        self,
        article_ids: list[str | int],
        output_path: Optional[str | Path] = None,
    ) -> tuple[str, list[CitationFetchResult]]:
        """Birden fazla makale için RIS'leri toplar, tek dosyada
        birleştirir."""
        all_entries: list[str] = []
        results: list[CitationFetchResult] = []

        for i, aid in enumerate(article_ids, 1):
            logger.info(f"[{i}/{len(article_ids)}] RIS: {aid}")
            result = self.fetch_ris(aid)
            results.append(result)
            if result.success and result.text:
                all_entries.append(result.text.strip())

        # RIS dosyalarında her kayıt 'ER  -' ile biter, aralarında
        # boş satır olur
        combined = "\n\n".join(all_entries)

        if output_path and combined:
            path = Path(output_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(combined, encoding="utf-8")
            logger.info(
                f"Birleştirilmiş RIS kaydedildi: {path} "
                f"({len(all_entries)} kayıt)"
            )

        return combined, results
