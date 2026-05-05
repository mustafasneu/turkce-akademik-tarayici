"""
Türkçe Akademik Tarayıcı — Audit Log

Halüsinasyon-Sıfır Katman 3: Her fetch işlemi için JSON kaydı tutar.
Reviewer veya jüri "bu atıf nereden geldi?" diye sorarsa, audit log
tam kanıt zinciri sunar.

Tasarım:
- Her oturum için ayrı dosya: provenance_<timestamp>.json
- JSONL (her satırda bir kayıt) formatında — toplu işler için verimli
- Append-only — kayıtlar silinmez, üzerine yazılmaz
- SHA-256 hash'leri saklı — içerik değişikliği tespit edilebilir
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class AuditRecord:
    """Tek bir fetch/işlem için audit kaydı."""

    citation_id: str
    source_url: str
    fetched_at: str
    source: str  # "tezara" veya "dergipark"
    operation: str  # "search", "detail", "pdf_download", "citation_export"
    raw_html_hash: Optional[str]
    extracted_fields: dict[str, Any] = field(default_factory=dict)
    verification_status: str = "unverified"  # verified|partial|failed|skipped
    pdf_downloaded: bool = False
    pdf_path: Optional[str] = None
    license: Optional[str] = None
    error: Optional[str] = None
    extra: dict[str, Any] = field(default_factory=dict)


class AuditLogger:
    """JSONL formatında provenance log yazar.

    Kullanım:
        with AuditLogger("./output") as audit:
            audit.record(AuditRecord(...))
    """

    def __init__(self, output_dir: str | Path = "./output"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Oturum başına benzersiz dosya adı
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.log_path = self.output_dir / f"provenance_{ts}.jsonl"
        self.session_started_at = datetime.now(timezone.utc).isoformat()
        self._record_count = 0

        # Oturum başlangıç kaydı
        self._write_meta({
            "type": "session_start",
            "started_at": self.session_started_at,
            "skill": "turkce-akademik-tarayici",
            "version": "1.0.0",
        })

    def _write_meta(self, meta: dict[str, Any]) -> None:
        """Meta bilgi (oturum başlangıç/bitiş) yazar."""
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(meta, ensure_ascii=False) + "\n")

    def record(self, record: AuditRecord) -> None:
        """Bir audit kaydını JSONL dosyasına ekler."""
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")
        self._record_count += 1

    def record_simple(
        self,
        source: str,
        operation: str,
        url: str,
        citation_id: str,
        fetched_at: str,
        content_hash: Optional[str] = None,
        success: bool = True,
        error: Optional[str] = None,
        **extra: Any,
    ) -> None:
        """Kolay kullanım için hızlı record metodu."""
        record = AuditRecord(
            citation_id=citation_id,
            source_url=url,
            fetched_at=fetched_at,
            source=source,
            operation=operation,
            raw_html_hash=content_hash,
            verification_status="verified" if success else "failed",
            error=error,
            extra=extra,
        )
        self.record(record)

    def summary(self) -> dict[str, Any]:
        """Oturum özetini döner."""
        return {
            "log_path": str(self.log_path),
            "session_started_at": self.session_started_at,
            "record_count": self._record_count,
        }

    def close(self) -> None:
        """Oturumu kapat ve özet meta yaz."""
        self._write_meta({
            "type": "session_end",
            "ended_at": datetime.now(timezone.utc).isoformat(),
            "record_count": self._record_count,
        })
        logger.info(
            f"Audit log kapatıldı: {self.log_path} "
            f"({self._record_count} kayıt)"
        )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def read_audit_log(log_path: str | Path) -> list[dict[str, Any]]:
    """JSONL audit log'unu okur, kayıt listesi döner."""
    records = []
    with open(log_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records
