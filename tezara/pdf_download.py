"""
Tezara — PDF İndirici

Tezara, PDF'leri kendi sunucusunda barındırmaz; YÖK Ulusal Tez
Merkezi'ne yönlendirir:
    tez.yok.gov.tr/UlusalTezMerkezi/TezGoster?key=...

Halüsinasyon-Sıfır Prensibi:
- PDF URL'i thesis_detail modülünden gelir; biz uydurmayız
- İzinsiz tez varsa indirmeyiz, "kapali" durumunu raporlarız
- Her indirme için audit kaydı tutulur (SHA-256 hash + lisans bilgisi)

Lisans Notu:
- YÖK lisansı tezin kendisine aittir
- Skill PDF'i kişisel akademik kullanım için indirir
- Yeniden dağıtım kullanıcının sorumluluğundadır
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
class PdfDownloadResult:
    """Bir PDF indirme işleminin sonucu."""

    tez_no: str
    source_url: str  # Tezara tez sayfası
    pdf_source_url: Optional[str]  # Gerçek PDF URL'i (YÖK)
    output_path: Optional[str]
    fetched_at: Optional[str]
    content_hash: Optional[str]  # SHA-256 of PDF
    file_size_bytes: Optional[int]
    success: bool
    erisim_durumu: str  # "izinli" | "kapali" | "bilinmiyor"
    error: Optional[str] = None
    license_note: str = "YÖK Ulusal Tez Merkezi lisansı geçerlidir."


class TezaraPdfDownloader:
    """Tezara üzerinden izinli tezlerin PDF'lerini indirir.

    Kullanım:
        downloader = TezaraPdfDownloader(output_dir="./pdfs")
        result = downloader.download_from_metadata(metadata)
        if result.success:
            print(f"İndirildi: {result.output_path}")
    """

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
        """Dosya adına uygun hale getirir.

        Türkçe karakterleri korur (modern dosya sistemleri UTF-8 destekler),
        sadece dosya sistemi için sorunlu karakterleri temizler.
        """
        if not text:
            return "anonim"
        # Sorunlu karakterleri kaldır: / \ : * ? " < > |
        cleaned = re.sub(r"[/\\:*?\"<>|]", "_", text)
        # Birden fazla boşluğu tek boşluk yap
        cleaned = re.sub(r"\s+", "_", cleaned.strip())
        # Çok uzun parçaları kısalt
        if len(cleaned) > max_len:
            cleaned = cleaned[:max_len]
        return cleaned or "anonim"

    def _build_filename(
        self,
        tez_no: str,
        yazar: Optional[str] = None,
        yil: Optional[int] = None,
    ) -> str:
        """Standart dosya adı: tezara_{tez_no}_{yazar_soyad}_{yil}.pdf"""
        parts = ["tezara", str(tez_no)]

        if yazar:
            # Yazar soyadı: son kelime
            yazar_soyad = yazar.strip().split()[-1] if yazar.strip() else "anonim"
            parts.append(self._sanitize_filename_part(yazar_soyad, max_len=30))

        if yil:
            parts.append(str(yil))

        return "_".join(parts) + ".pdf"

    def download(
        self,
        tez_no: str,
        pdf_url: str,
        erisim_durumu: str = "bilinmiyor",
        source_url: Optional[str] = None,
        yazar: Optional[str] = None,
        yil: Optional[int] = None,
    ) -> PdfDownloadResult:
        """Verilen PDF URL'inden indirme yapar.

        Args:
            tez_no: Tezara kanonik tez numarası
            pdf_url: PDF'in tam URL'i (genelde YÖK)
            erisim_durumu: thesis_detail'den gelen durum
            source_url: Tezara tez sayfası URL'i (audit için)
            yazar: Dosya adı için yazar adı (opsiyonel)
            yil: Dosya adı için yıl (opsiyonel)

        Returns:
            PdfDownloadResult — başarılı veya başarısız durumu detaylı
        """
        if source_url is None:
            source_url = f"https://tezara.org/theses/{tez_no}"

        # İzinsiz tez kontrolü
        if erisim_durumu == "kapali":
            return PdfDownloadResult(
                tez_no=tez_no,
                source_url=source_url,
                pdf_source_url=None,
                output_path=None,
                fetched_at=None,
                content_hash=None,
                file_size_bytes=None,
                success=False,
                erisim_durumu=erisim_durumu,
                error="PDF erişime kapalı (yazar izni yok).",
            )

        if not pdf_url:
            return PdfDownloadResult(
                tez_no=tez_no,
                source_url=source_url,
                pdf_source_url=None,
                output_path=None,
                fetched_at=None,
                content_hash=None,
                file_size_bytes=None,
                success=False,
                erisim_durumu=erisim_durumu,
                error="PDF URL'i bulunamadı.",
            )

        # Hedef dosya yolu
        filename = self._build_filename(tez_no, yazar=yazar, yil=yil)
        output_path = self.output_dir / filename

        # Üzerine yazma kontrolü
        if output_path.exists() and not self.overwrite:
            file_size = output_path.stat().st_size
            logger.info(
                f"Tez {tez_no} zaten indirilmiş: {output_path} "
                f"({file_size} bytes). Tekrar indirme atlandı."
            )
            return PdfDownloadResult(
                tez_no=tez_no,
                source_url=source_url,
                pdf_source_url=pdf_url,
                output_path=str(output_path),
                fetched_at=None,
                content_hash=None,  # Yeniden hash alınmaz; cache
                file_size_bytes=file_size,
                success=True,
                erisim_durumu=erisim_durumu,
                error="Zaten mevcut (cached).",
            )

        # İndirme
        logger.info(f"Tez {tez_no} indiriliyor: {pdf_url}")
        result: FetchResult = self.client.fetch_binary(
            url=pdf_url,
            output_path=str(output_path),
        )

        if not result.success:
            return PdfDownloadResult(
                tez_no=tez_no,
                source_url=source_url,
                pdf_source_url=pdf_url,
                output_path=None,
                fetched_at=result.fetched_at,
                content_hash=None,
                file_size_bytes=None,
                success=False,
                erisim_durumu=erisim_durumu,
                error=f"İndirme başarısız: {result.error}",
            )

        # Dosya gerçekten PDF mi? Magic bytes kontrolü
        if not self._is_valid_pdf(output_path):
            # Bozuk dosyayı sil
            try:
                output_path.unlink()
            except OSError:
                pass
            return PdfDownloadResult(
                tez_no=tez_no,
                source_url=source_url,
                pdf_source_url=pdf_url,
                output_path=None,
                fetched_at=result.fetched_at,
                content_hash=result.content_hash,
                file_size_bytes=None,
                success=False,
                erisim_durumu=erisim_durumu,
                error=(
                    "İndirilen dosya geçerli PDF değil "
                    "(YÖK login gerekiyor olabilir)."
                ),
            )

        file_size = output_path.stat().st_size

        return PdfDownloadResult(
            tez_no=tez_no,
            source_url=source_url,
            pdf_source_url=pdf_url,
            output_path=str(output_path),
            fetched_at=result.fetched_at,
            content_hash=result.content_hash,
            file_size_bytes=file_size,
            success=True,
            erisim_durumu=erisim_durumu,
        )

    @staticmethod
    def _is_valid_pdf(path: Path) -> bool:
        """Dosyanın geçerli PDF olup olmadığını magic bytes ile kontrol
        eder. PDF dosyaları '%PDF-' ile başlar."""
        try:
            with open(path, "rb") as f:
                header = f.read(5)
                return header == b"%PDF-"
        except (OSError, IOError):
            return False

    def download_from_metadata(self, metadata) -> PdfDownloadResult:
        """ThesisMetadata objesinden direkt PDF indirir.

        thesis_detail.py modülünden dönen metadata'yı kabul eder.
        """
        return self.download(
            tez_no=metadata.tez_no,
            pdf_url=metadata.pdf_url or "",
            erisim_durumu=metadata.pdf_erisim or "bilinmiyor",
            source_url=metadata.source_url,
            yazar=metadata.yazar,
            yil=metadata.yil,
        )

    def download_batch(
        self,
        metadatas: list,
        skip_locked: bool = True,
    ) -> list[PdfDownloadResult]:
        """Birden fazla tez için toplu indirme yapar.

        Args:
            metadatas: ThesisMetadata listesi
            skip_locked: True ise erisim_durumu="kapali" olanları atla

        Returns:
            Her tez için PdfDownloadResult listesi
        """
        results: list[PdfDownloadResult] = []

        for i, metadata in enumerate(metadatas, 1):
            if skip_locked and metadata.pdf_erisim == "kapali":
                logger.debug(
                    f"[{i}/{len(metadatas)}] Tez {metadata.tez_no} "
                    f"izinsiz, atlanıyor."
                )
                results.append(
                    PdfDownloadResult(
                        tez_no=metadata.tez_no,
                        source_url=metadata.source_url,
                        pdf_source_url=None,
                        output_path=None,
                        fetched_at=None,
                        content_hash=None,
                        file_size_bytes=None,
                        success=False,
                        erisim_durumu="kapali",
                        error="PDF erişime kapalı, atlandı.",
                    )
                )
                continue

            logger.info(f"[{i}/{len(metadatas)}] Tez {metadata.tez_no}")
            result = self.download_from_metadata(metadata)
            results.append(result)

        return results

    def summary(self, results: list[PdfDownloadResult]) -> dict:
        """Toplu indirme özeti."""
        total = len(results)
        successful = sum(1 for r in results if r.success)
        locked = sum(1 for r in results if r.erisim_durumu == "kapali")
        failed = total - successful - locked
        total_size = sum(
            r.file_size_bytes or 0 for r in results if r.success
        )

        return {
            "total": total,
            "successful": successful,
            "locked": locked,
            "failed": failed,
            "total_size_bytes": total_size,
            "total_size_mb": round(total_size / 1024 / 1024, 2),
        }
