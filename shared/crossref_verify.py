"""
Türkçe Akademik Tarayıcı — CrossRef Doğrulama (Opsiyonel)

Bu modül DergiPark makalelerinden gelen DOI'leri CrossRef API ile
doğrular. Yazar, yıl, dergi, sayfa bilgilerinin tutarlılığını kontrol
eder.

ÖNEMLİ: Bu modül DEFAULT KAPALI'dır. Sadece kullanıcı --verify-crossref
flag'ini açtığında çalışır. DergiPark zaten temiz veri verir; CrossRef
ek bir güvenlik katmanıdır.

CrossRef API:
- Ücretsiz, kayıt gerektirmez
- Rate limit: ~50 istek/saniye public
- Endpoint: https://api.crossref.org/works/{DOI}
- User-Agent zorunlu (saygılı kullanım için)

Halüsinasyon-Sıfır Açısından:
- DergiPark verisi ile CrossRef verisi karşılaştırılır
- Tutarsızlık varsa flag'lenir, kullanıcıya raporlanır
- Otomatik düzeltme yapılmaz; kullanıcı son kararı verir
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from .http_client import RespectfulHttpClient, get_default_client

logger = logging.getLogger(__name__)


CROSSREF_API_BASE = "https://api.crossref.org/works"


@dataclass
class FieldComparison:
    """Tek bir alanın karşılaştırma sonucu."""

    field_name: str
    dergipark_value: Optional[str]
    crossref_value: Optional[str]
    match: bool
    note: str = ""


@dataclass
class VerificationResult:
    """Bir DOI'nin CrossRef doğrulama sonucu."""

    doi: str
    success: bool  # CrossRef'ten veri alındı mı
    article_id: Optional[str] = None  # DergiPark article_id
    overall_status: str = "unverified"  # verified | partial | failed | error
    comparisons: list[FieldComparison] = field(default_factory=list)
    crossref_url: Optional[str] = None
    error: Optional[str] = None

    @property
    def mismatch_count(self) -> int:
        return sum(1 for c in self.comparisons if not c.match)

    @property
    def match_count(self) -> int:
        return sum(1 for c in self.comparisons if c.match)


class CrossRefVerifier:
    """DergiPark makalelerinin DOI'lerini CrossRef ile doğrular.

    Kullanım:
        verifier = CrossRefVerifier()
        result = verifier.verify_metadata(article_metadata)
        if result.overall_status == "verified":
            print("Tüm alanlar tutarlı")
        else:
            print(f"{result.mismatch_count} tutarsızlık var:")
            for c in result.comparisons:
                if not c.match:
                    print(f"  {c.field_name}: DergiPark={c.dergipark_value} | "
                          f"CrossRef={c.crossref_value}")
    """

    def __init__(
        self,
        client: Optional[RespectfulHttpClient] = None,
        contact_email: Optional[str] = None,
    ):
        """
        Args:
            client: HTTP istemci (rate limit için ortak)
            contact_email: CrossRef "Polite Pool" için (opsiyonel,
                          ama önerilir — daha hızlı yanıt verir)
        """
        self.client = client or get_default_client()
        self.contact_email = contact_email

        # CrossRef Polite Pool için User-Agent güncelle
        if contact_email:
            ua = self.client.session.headers.get("User-Agent", "")
            self.client.session.headers["User-Agent"] = (
                f"{ua} (mailto:{contact_email})"
            )

    @staticmethod
    def _clean_doi(doi: str) -> str:
        """DOI'i normalize eder.

        Kabul edilen formatlar:
        - 10.35414/akufemubid.1484569
        - https://doi.org/10.35414/akufemubid.1484569
        - doi.org/10.35414/akufemubid.1484569
        """
        doi = doi.strip().lower()
        # https://doi.org/ prefix'ini kaldır
        doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi)
        doi = re.sub(r"^doi:\s*", "", doi)
        return doi

    def fetch_crossref(self, doi: str) -> tuple[Optional[dict[str, Any]], Optional[str]]:
        """CrossRef API'den DOI metadata'sını çeker.

        Returns:
            (metadata_dict, error_message)
        """
        clean_doi = self._clean_doi(doi)
        url = f"{CROSSREF_API_BASE}/{clean_doi}"

        result = self.client.fetch(url)

        if not result.success:
            return None, f"CrossRef fetch başarısız: {result.error}"

        if not result.text:
            return None, "CrossRef boş yanıt döndü"

        import json
        try:
            data = json.loads(result.text)
        except json.JSONDecodeError as e:
            return None, f"CrossRef JSON parse hatası: {e}"

        # CrossRef yanıtı: {"status": "ok", "message": {...}}
        if data.get("status") != "ok":
            return None, f"CrossRef status: {data.get('status')}"

        return data.get("message"), None

    @staticmethod
    def _normalize_for_compare(text: Optional[str]) -> str:
        """Karşılaştırma için metni normalize eder."""
        if not text:
            return ""
        text = text.lower().strip()
        # Türkçe karakter normalizasyonu
        tr_map = {
            "ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u",
        }
        for tr, latin in tr_map.items():
            text = text.replace(tr, latin)
        # Noktalama temizliği
        text = re.sub(r"[^\w\s]", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    def _compare_year(
        self,
        dergipark_date: Optional[str],
        crossref_data: dict[str, Any],
    ) -> FieldComparison:
        """Yayın yılı karşılaştırması."""
        # DergiPark: "2024-12-02" formatı
        dp_year: Optional[str] = None
        if dergipark_date:
            match = re.match(r"^(\d{4})", dergipark_date)
            if match:
                dp_year = match.group(1)

        # CrossRef: "issued" -> "date-parts" -> [[2024, 12, 2]]
        cr_year: Optional[str] = None
        issued = crossref_data.get("issued", {})
        date_parts = issued.get("date-parts", [[]])
        if date_parts and date_parts[0]:
            cr_year = str(date_parts[0][0])

        match = dp_year == cr_year if dp_year and cr_year else False
        return FieldComparison(
            field_name="year",
            dergipark_value=dp_year,
            crossref_value=cr_year,
            match=match,
            note="Yayın yılı tutarlı." if match else "Yıl uyuşmuyor!",
        )

    def _compare_journal(
        self,
        dergipark_journal: Optional[str],
        crossref_data: dict[str, Any],
    ) -> FieldComparison:
        """Dergi adı karşılaştırması."""
        cr_journals = crossref_data.get("container-title", [])
        cr_journal = cr_journals[0] if cr_journals else None

        if not dergipark_journal or not cr_journal:
            return FieldComparison(
                field_name="journal",
                dergipark_value=dergipark_journal,
                crossref_value=cr_journal,
                match=False,
                note="Karşılaştırma yapılamadı (eksik veri).",
            )

        dp_norm = self._normalize_for_compare(dergipark_journal)
        cr_norm = self._normalize_for_compare(cr_journal)

        # Birinin diğerini içermesi yeterli (kısaltma vs tam ad farkı)
        match = dp_norm == cr_norm or dp_norm in cr_norm or cr_norm in dp_norm

        return FieldComparison(
            field_name="journal",
            dergipark_value=dergipark_journal,
            crossref_value=cr_journal,
            match=match,
            note="Dergi adı eşleşiyor." if match else "Dergi adı farklı!",
        )

    def _compare_first_author(
        self,
        dergipark_authors: list,
        crossref_data: dict[str, Any],
    ) -> FieldComparison:
        """İlk yazar karşılaştırması."""
        # DergiPark: ArticleAuthor listesi
        dp_first: Optional[str] = None
        if dergipark_authors:
            first = dergipark_authors[0]
            if hasattr(first, "full_name"):
                dp_first = first.full_name
            elif isinstance(first, str):
                dp_first = first

        # CrossRef: "author" -> [{"given": "...", "family": "..."}]
        cr_first: Optional[str] = None
        cr_authors = crossref_data.get("author", [])
        if cr_authors:
            family = cr_authors[0].get("family", "")
            given = cr_authors[0].get("given", "")
            cr_first = f"{given} {family}".strip()

        if not dp_first or not cr_first:
            return FieldComparison(
                field_name="first_author",
                dergipark_value=dp_first,
                crossref_value=cr_first,
                match=False,
                note="Karşılaştırma yapılamadı (eksik veri).",
            )

        # Soyad karşılaştırması (en kararlı parça)
        dp_soyad = dp_first.strip().split()[-1].lower() if dp_first.split() else ""
        cr_soyad = (
            cr_authors[0].get("family", "").lower()
            if cr_authors and cr_authors[0].get("family")
            else ""
        )

        # Türkçe karakter normalize
        tr_map = {"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u"}
        for tr, latin in tr_map.items():
            dp_soyad = dp_soyad.replace(tr, latin)
            cr_soyad = cr_soyad.replace(tr, latin)

        match = dp_soyad == cr_soyad

        return FieldComparison(
            field_name="first_author",
            dergipark_value=dp_first,
            crossref_value=cr_first,
            match=match,
            note=(
                "İlk yazar soyadı eşleşiyor." if match
                else "İlk yazar soyadı farklı!"
            ),
        )

    def _compare_pages(
        self,
        dergipark_first: Optional[str],
        dergipark_last: Optional[str],
        crossref_data: dict[str, Any],
    ) -> FieldComparison:
        """Sayfa numarası karşılaştırması."""
        dp_pages: Optional[str] = None
        if dergipark_first and dergipark_last:
            dp_pages = f"{dergipark_first}-{dergipark_last}"
        elif dergipark_first:
            dp_pages = dergipark_first

        cr_pages = crossref_data.get("page")

        if not dp_pages or not cr_pages:
            return FieldComparison(
                field_name="pages",
                dergipark_value=dp_pages,
                crossref_value=cr_pages,
                match=False,
                note="Karşılaştırma yapılamadı (eksik veri).",
            )

        # CrossRef "1355-1363" veya "1355" formatında olabilir
        match = dp_pages.replace(" ", "") == str(cr_pages).replace(" ", "")

        return FieldComparison(
            field_name="pages",
            dergipark_value=dp_pages,
            crossref_value=cr_pages,
            match=match,
            note="Sayfa numaraları eşleşiyor." if match else "Sayfalar farklı!",
        )

    def verify_metadata(self, metadata) -> VerificationResult:
        """ArticleMetadata'yı CrossRef ile doğrular.

        Args:
            metadata: dergipark.article_metadata.ArticleMetadata

        Returns:
            VerificationResult — tüm karşılaştırmalar dahil
        """
        if not metadata.doi:
            return VerificationResult(
                doi="",
                success=False,
                article_id=metadata.article_id,
                overall_status="error",
                error="DOI yok, doğrulama yapılamaz.",
            )

        crossref_data, error = self.fetch_crossref(metadata.doi)

        if error or not crossref_data:
            return VerificationResult(
                doi=metadata.doi,
                success=False,
                article_id=metadata.article_id,
                overall_status="error",
                error=error or "CrossRef veri yok",
            )

        # Karşılaştırmalar
        comparisons = [
            self._compare_year(metadata.publication_date, crossref_data),
            self._compare_journal(metadata.journal_title, crossref_data),
            self._compare_first_author(metadata.authors, crossref_data),
            self._compare_pages(
                metadata.first_page, metadata.last_page, crossref_data
            ),
        ]

        # Genel durum
        match_count = sum(1 for c in comparisons if c.match)
        total = len(comparisons)

        if match_count == total:
            overall = "verified"
        elif match_count >= total - 1:  # 1 mismatch tolere
            overall = "partial"
        else:
            overall = "failed"

        return VerificationResult(
            doi=metadata.doi,
            success=True,
            article_id=metadata.article_id,
            overall_status=overall,
            comparisons=comparisons,
            crossref_url=f"https://doi.org/{self._clean_doi(metadata.doi)}",
        )

    def verify_batch(
        self,
        metadatas: list,
    ) -> list[VerificationResult]:
        """Birden fazla makaleyi CrossRef ile doğrular."""
        results: list[VerificationResult] = []

        for i, metadata in enumerate(metadatas, 1):
            if not metadata.doi:
                logger.debug(
                    f"[{i}/{len(metadatas)}] DOI yok, atlanıyor: "
                    f"{metadata.article_id}"
                )
                results.append(VerificationResult(
                    doi="",
                    success=False,
                    article_id=metadata.article_id,
                    overall_status="skipped",
                    error="DOI yok",
                ))
                continue

            logger.info(
                f"[{i}/{len(metadatas)}] CrossRef doğrulama: {metadata.doi}"
            )
            result = self.verify_metadata(metadata)
            results.append(result)

        return results

    def summary(self, results: list[VerificationResult]) -> dict[str, Any]:
        """Toplu doğrulama özeti."""
        total = len(results)
        verified = sum(1 for r in results if r.overall_status == "verified")
        partial = sum(1 for r in results if r.overall_status == "partial")
        failed = sum(1 for r in results if r.overall_status == "failed")
        errors = sum(1 for r in results if r.overall_status == "error")
        skipped = sum(1 for r in results if r.overall_status == "skipped")

        return {
            "total": total,
            "verified": verified,
            "partial": partial,
            "failed": failed,
            "errors": errors,
            "skipped": skipped,
            "verification_rate": round(verified / total * 100, 1) if total else 0.0,
        }
