"""
DergiPark — PDF İndirici

DergiPark çoğunlukla CC BY-NC (Creative Commons Attribution-NonCommercial)
lisanslı açık erişim makaleler barındırır. Bu modül citation_pdf_url
üzerinden makale PDF'lerini indirir.

Halüsinasyon-Sıfır Prensibi:
- PDF URL'i article_metadata modülünden gelir
- Lisans bilgisi article_metadata'dan alınır ve her PDF için saklanır
- Magic bytes ile PDF doğrulaması yapılır

Lisans Notları:
- CC BY-NC 4.0: Atıf vererek, ticari olmayan amaçla kullanılabilir
- CC BY 4.0: Atıf vererek serbest kullanım
- Bazı dergiler farklı lisans kullanabilir; her makalede ayrı kaydedilir
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from shared.http_client import (
    FetchResult,
    RespectfulHttpClient,
    get_default_client,
)

logger = logging.getLogger(__name__)


@dataclass
class DergiParkPdfDownloadResult:
    """Bir DergiPark PDF indirme işleminin sonucu."""

    article_id: str
    journal_slug: str
    source_url: str  # DergiPark makale sayfası
    pdf_source_url: Optional[str]
    output_path: Optional[str]
    fetched_at: Optional[str]
    content_hash: Optional[str]  # SHA-256
    file_size_bytes: Optional[int]
    success: bool
    license: Optional[str] = None  # örn: "CC BY-NC 4.0"
    license_url: Optional[str] = None
    error: Optional[str] = None


class DergiParkPdfDownloader:
    """DergiPark makale PDF'lerini indirir.

    Kullanım:
        downloader = DergiParkPdfDownloader(output_dir="./pdfs")
        result = downloader.download_from_metadata(metadata)
        if result.success:
            print(f"İndirildi: {result.output_path} (lisans: {result.license})")
    """

    BASE_URL = "https://dergipark.org.tr"

    def __init__(
        self,
        output_dir: str | Path = "./output/pdfs",
        client: Optional[RespectfulHttpClient] = None,
        overwrite: bool = False,
    ):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.client = client or get_default_client()
        self.overwrite = overwrite

    @staticmethod
    def _sanitize_filename_part(text: Optional[str], max_len: int = 50) -> str:
        """Dosya adına uygun hale getirir."""
        if not text:
            return "anonim"
        cleaned = re.sub(r"[/\\:*?\"<>|]", "_", text)
        cleaned = re.sub(r"\s+", "_", cleaned.strip())
        if len(cleaned) > max_len:
            cleaned = cleaned[:max_len]
        return cleaned or "anonim"

    def _build_filename(
        self,
        article_id: str,
        journal_slug: str,
        first_author: Optional[str] = None,
        year: Optional[int | str] = None,
    ) -> str:
        """Standart dosya adı:
        dergipark_{slug}_{yıl}_{yazar_soyad}_{id}.pdf
        """
        parts = ["dergipark", self._sanitize_filename_part(journal_slug, 30)]

        if year:
            parts.append(str(year))

        if first_author:
            yazar_soyad = first_author.strip().split()[-1] if first_author.strip() else "anonim"
            parts.append(self._sanitize_filename_part(yazar_soyad, 30))

        parts.append(str(article_id))

        return "_".join(parts) + ".pdf"

    @staticmethod
    def _is_valid_pdf(path: Path) -> bool:
        """Dosyanın geçerli PDF olup olmadığını magic bytes ile kontrol
        eder."""
        try:
            with open(path, "rb") as f:
                header = f.read(5)
                return header == b"%PDF-"
        except (OSError, IOError):
            return False

    def download(
        self,
        article_id: str,
        journal_slug: str,
        pdf_url: str,
        source_url: Optional[str] = None,
        first_author: Optional[str] = None,
        year: Optional[int | str] = None,
        license_name: Optional[str] = None,
        license_url: Optional[str] = None,
    ) -> DergiParkPdfDownloadResult:
        """Verilen PDF URL'inden indirme yapar.

        Args:
            article_id: DergiPark makale ID'si
            journal_slug: Dergi slug'ı
            pdf_url: PDF tam URL'i (mutlak)
            source_url: Makale sayfası URL'i
            first_author: Dosya adı için ilk yazar
            year: Dosya adı için yayın yılı
            license_name: CC BY-NC 4.0 vb.
            license_url: Creative Commons URL'i

        Returns:
            DergiParkPdfDownloadResult
        """
        if source_url is None:
            source_url = (
                f"{self.BASE_URL}/tr/pub/{journal_slug}/article/{article_id}"
            )

        if not pdf_url:
            return DergiParkPdfDownloadResult(
                article_id=article_id,
                journal_slug=journal_slug,
                source_url=source_url,
                pdf_source_url=None,
                output_path=None,
                fetched_at=None,
                content_hash=None,
                file_size_bytes=None,
                success=False,
                license=license_name,
                license_url=license_url,
                error="PDF URL'i bulunamadı.",
            )

        # PDF URL relatifse mutlak yap
        if not pdf_url.startswith("http"):
            pdf_url = self.BASE_URL + pdf_url

        # Hedef dosya yolu
        filename = self._build_filename(
            article_id=article_id,
            journal_slug=journal_slug,
            first_author=first_author,
            year=year,
        )
        output_path = self.output_dir / filename

        # Cache kontrolü
        if output_path.exists() and not self.overwrite:
            file_size = output_path.stat().st_size
            logger.info(
                f"Makale {article_id} zaten indirilmiş: {output_path} "
                f"({file_size} bytes). Tekrar indirme atlandı."
            )
            return DergiParkPdfDownloadResult(
                article_id=article_id,
                journal_slug=journal_slug,
                source_url=source_url,
                pdf_source_url=pdf_url,
                output_path=str(output_path),
                fetched_at=None,
                content_hash=None,
                file_size_bytes=file_size,
                success=True,
                license=license_name,
                license_url=license_url,
                error="Zaten mevcut (cached).",
            )

        # İndirme
        logger.info(f"DergiPark makale {article_id} indiriliyor: {pdf_url}")
        result: FetchResult = self.client.fetch_binary(
            url=pdf_url,
            output_path=str(output_path),
        )

        if not result.success:
            return DergiParkPdfDownloadResult(
                article_id=article_id,
                journal_slug=journal_slug,
                source_url=source_url,
                pdf_source_url=pdf_url,
                output_path=None,
                fetched_at=result.fetched_at,
                content_hash=None,
                file_size_bytes=None,
                success=False,
                license=license_name,
                license_url=license_url,
                error=f"İndirme başarısız: {result.error}",
            )

        # PDF doğrulaması
        if not self._is_valid_pdf(output_path):
            try:
                output_path.unlink()
            except OSError:
                pass
            return DergiParkPdfDownloadResult(
                article_id=article_id,
                journal_slug=journal_slug,
                source_url=source_url,
                pdf_source_url=pdf_url,
                output_path=None,
                fetched_at=result.fetched_at,
                content_hash=result.content_hash,
                file_size_bytes=None,
                success=False,
                license=license_name,
                license_url=license_url,
                error=(
                    "İndirilen dosya geçerli PDF değil "
                    "(login gerekiyor olabilir veya makale geri çekilmiş)."
                ),
            )

        file_size = output_path.stat().st_size

        return DergiParkPdfDownloadResult(
            article_id=article_id,
            journal_slug=journal_slug,
            source_url=source_url,
            pdf_source_url=pdf_url,
            output_path=str(output_path),
            fetched_at=result.fetched_at,
            content_hash=result.content_hash,
            file_size_bytes=file_size,
            success=True,
            license=license_name,
            license_url=license_url,
        )

    def download_from_metadata(self, metadata) -> DergiParkPdfDownloadResult:
        """ArticleMetadata objesinden direkt PDF indirir.

        article_metadata.py modülünden dönen metadata'yı kabul eder.
        """
        # İlk yazar adı
        first_author: Optional[str] = None
        if metadata.authors:
            first_author = metadata.authors[0].full_name

        # Yıl: publication_date'in ilk 4 hanesinden
        year: Optional[str] = None
        if metadata.publication_date:
            year_match = re.match(r"^(\d{4})", metadata.publication_date)
            if year_match:
                year = year_match.group(1)

        # PDF URL: pdf_full_url öncelikli, yoksa pdf_url
        pdf_url = metadata.pdf_full_url or metadata.pdf_url or ""

        return self.download(
            article_id=metadata.article_id,
            journal_slug=metadata.journal_slug,
            pdf_url=pdf_url,
            source_url=metadata.source_url,
            first_author=first_author,
            year=year,
            license_name=metadata.license,
            license_url=metadata.license_url,
        )

    def download_batch(
        self,
        metadatas: list,
    ) -> list[DergiParkPdfDownloadResult]:
        """Birden fazla makale için toplu indirme."""
        results: list[DergiParkPdfDownloadResult] = []

        for i, metadata in enumerate(metadatas, 1):
            logger.info(
                f"[{i}/{len(metadatas)}] DergiPark makale "
                f"{metadata.article_id}"
            )
            result = self.download_from_metadata(metadata)
            results.append(result)

        return results

    def summary(
        self, results: list[DergiParkPdfDownloadResult]
    ) -> dict:
        """Toplu indirme özeti, lisans dağılımı dahil."""
        total = len(results)
        successful = sum(1 for r in results if r.success)
        failed = total - successful
        total_size = sum(
            r.file_size_bytes or 0 for r in results if r.success
        )

        # Lisans dağılımı
        license_counts: dict[str, int] = {}
        for r in results:
            if r.success and r.license:
                license_counts[r.license] = license_counts.get(r.license, 0) + 1
            elif r.success:
                license_counts["Belirtilmemiş"] = (
                    license_counts.get("Belirtilmemiş", 0) + 1
                )

        return {
            "total": total,
            "successful": successful,
            "failed": failed,
            "total_size_bytes": total_size,
            "total_size_mb": round(total_size / 1024 / 1024, 2),
            "license_distribution": license_counts,
        }
