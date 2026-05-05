"""
Türkçe Akademik Tarayıcı — Tekrar Tespiti

Hem Tezara tezleri hem DergiPark makaleleri arasında tekrar eden
kayıtları tespit eder ve temizler.

Tekrar Tespit Stratejileri (sırayla denenir):

1. **Kanonik kimlik eşleşmesi (kesin)**:
   - Tezara: tez_no aynı
   - DergiPark: article_id + journal_slug aynı
   - DergiPark: DOI aynı

2. **Fuzzy matching (yaklaşık)**:
   - Başlık benzerliği (RapidFuzz token_set_ratio)
   - Yazar benzerliği (en az bir ortak yazar)
   - Yıl ±1 yıl tolerans
   - Skor ≥ 90 → tekrar olarak işaretle

3. **Karma kaynak (Tezara ↔ DergiPark)**:
   - Aynı yazarın aynı yıl benzer başlıklı çalışması olabilir
   - Bu durum genellikle: tez → makale dönüşümü (ayrı kaynaklar ama
     aynı içerik)
   - Skor ≥ 85 + yıl ±2 → "muhtemel ilişki" flag (otomatik silme yok)

Halüsinasyon-Sıfır Prensibi:
- Tüm karşılaştırmalar gerçek alanlardan yapılır
- "Muhtemel" eşleşmeler her zaman flag'lenir, otomatik silinmez
- Kullanıcı son kararı verir
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional, Union

try:
    from rapidfuzz import fuzz
    HAS_RAPIDFUZZ = True
except ImportError:
    HAS_RAPIDFUZZ = False
    logger = logging.getLogger(__name__)
    logger.warning(
        "rapidfuzz yüklü değil; fuzzy matching devre dışı. "
        "pip install rapidfuzz ile yükleyin."
    )

logger = logging.getLogger(__name__)


# Tekrar tespit eşikleri
TITLE_SIMILARITY_HIGH = 90  # Kesin tekrar
TITLE_SIMILARITY_MEDIUM = 85  # Muhtemel ilişki (flag)
YEAR_TOLERANCE = 1  # Aynı kaynak için
YEAR_TOLERANCE_CROSS_SOURCE = 2  # Tezara ↔ DergiPark


@dataclass
class DuplicateGroup:
    """Bir tekrar grubu — birden fazla kayıt aynı eseri temsil ediyor."""

    canonical_id: str  # Birincil seçilen kayıt ID'si
    canonical_source: str  # "tezara" | "dergipark"
    duplicates: list[dict[str, Any]] = field(default_factory=list)
    match_reason: str = ""  # "doi" | "tez_no" | "fuzzy_title_author"
    confidence: float = 1.0  # 0.0 - 1.0


@dataclass
class DeduplicationReport:
    """Tekrar tespit raporu."""

    total_input: int
    unique_count: int
    duplicate_count: int
    cross_source_links: int  # Tezara ↔ DergiPark muhtemel ilişkiler
    groups: list[DuplicateGroup] = field(default_factory=list)


def _normalize_title(title: Optional[str]) -> str:
    """Başlığı karşılaştırma için normalize eder.

    - Lowercase
    - Türkçe karakter normalizasyonu
    - Noktalama temizliği
    - Birden fazla boşluk → tek boşluk
    """
    if not title:
        return ""
    text = title.lower()

    # Türkçe karakterleri normalize et
    tr_map = {
        "ç": "c", "ğ": "g", "ı": "i", "i̇": "i",
        "ö": "o", "ş": "s", "ü": "u",
    }
    for tr, latin in tr_map.items():
        text = text.replace(tr, latin)

    # Noktalama → boşluk
    text = re.sub(r"[^\w\s]", " ", text)

    # Birden fazla boşluk → tek
    text = re.sub(r"\s+", " ", text).strip()

    return text


def _normalize_author(author: Optional[str]) -> str:
    """Yazar adını karşılaştırma için normalize eder.

    Soyadı çıkarır ve normalize eder (en kararlı parça).
    """
    if not author:
        return ""
    parts = author.strip().split()
    if not parts:
        return ""
    # Son kelime soyad
    soyad = parts[-1].lower()
    # Türkçe → latin
    tr_map = {
        "ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u",
    }
    for tr, latin in tr_map.items():
        soyad = soyad.replace(tr, latin)
    # Sadece harfleri tut
    soyad = re.sub(r"[^a-z]", "", soyad)
    return soyad


def _title_similarity(t1: Optional[str], t2: Optional[str]) -> float:
    """İki başlığın benzerlik skoru (0-100). RapidFuzz yoksa basit
    benzerlik kullanılır."""
    n1 = _normalize_title(t1)
    n2 = _normalize_title(t2)
    if not n1 or not n2:
        return 0.0

    if HAS_RAPIDFUZZ:
        return fuzz.token_set_ratio(n1, n2)
    else:
        # Basit fallback: kelime kesişim oranı
        words1 = set(n1.split())
        words2 = set(n2.split())
        if not words1 or not words2:
            return 0.0
        intersection = len(words1 & words2)
        union = len(words1 | words2)
        return 100.0 * intersection / union if union > 0 else 0.0


def _share_author(authors1: list[str], authors2: list[str]) -> bool:
    """İki kayıt arasında en az bir ortak yazar var mı?"""
    norm1 = {_normalize_author(a) for a in authors1 if a}
    norm2 = {_normalize_author(a) for a in authors2 if a}
    norm1.discard("")
    norm2.discard("")
    return bool(norm1 & norm2)


def _extract_record_id(record: Any) -> tuple[str, str]:
    """Bir kayıttan (source, id) çıkarır.

    Tezara: ("tezara", tez_no)
    DergiPark: ("dergipark", journal_slug + "/" + article_id)
    """
    # Duck typing — hangi tip olduğunu alanlarına bakarak anla
    if hasattr(record, "tez_no"):
        return ("tezara", str(record.tez_no))
    if hasattr(record, "article_id") and hasattr(record, "journal_slug"):
        return (
            "dergipark",
            f"{record.journal_slug}/{record.article_id}",
        )
    raise ValueError(f"Bilinmeyen kayıt tipi: {type(record)}")


def _extract_title(record: Any) -> Optional[str]:
    """Kayıttan başlık çıkarır (TR öncelikli)."""
    if hasattr(record, "baslik_tr") and record.baslik_tr:
        return record.baslik_tr
    if hasattr(record, "baslik_en") and record.baslik_en:
        return record.baslik_en
    if hasattr(record, "title_tr") and record.title_tr:
        return record.title_tr
    if hasattr(record, "title") and record.title:
        return record.title
    if hasattr(record, "title_en") and record.title_en:
        return record.title_en
    return None


def _extract_authors(record: Any) -> list[str]:
    """Kayıttan yazar listesi çıkarır."""
    if hasattr(record, "yazar") and record.yazar:
        return [record.yazar]
    if hasattr(record, "authors") and record.authors:
        # DergiPark: ArticleAuthor objesi listesi
        result = []
        for a in record.authors:
            if hasattr(a, "full_name"):
                result.append(a.full_name)
            elif isinstance(a, str):
                result.append(a)
        return result
    return []


def _extract_year(record: Any) -> Optional[int]:
    """Kayıttan yıl çıkarır."""
    if hasattr(record, "yil") and record.yil:
        return record.yil
    if hasattr(record, "publication_year") and record.publication_year:
        return record.publication_year
    if hasattr(record, "publication_date") and record.publication_date:
        match = re.match(r"^(\d{4})", str(record.publication_date))
        if match:
            return int(match.group(1))
    return None


def _extract_doi(record: Any) -> Optional[str]:
    """Kayıttan DOI çıkarır (sadece DergiPark'ta olur)."""
    if hasattr(record, "doi") and record.doi:
        return record.doi.lower().strip()
    return None


def deduplicate(
    records: list,
    flag_cross_source: bool = True,
) -> tuple[list, DeduplicationReport]:
    """Bir kayıt listesinden tekrar edenleri temizler.

    Args:
        records: Tezara veya DergiPark kayıtlarının karma listesi
        flag_cross_source: True ise Tezara ↔ DergiPark muhtemel
                           ilişkileri rapor eder ama silmez

    Returns:
        (unique_records, report)

        - unique_records: Tekrarlardan arındırılmış liste
        - report: Detaylı tekrar raporu
    """
    if not records:
        return [], DeduplicationReport(0, 0, 0, 0)

    seen_ids: set[tuple[str, str]] = set()
    seen_dois: dict[str, int] = {}  # DOI → record index
    groups: list[DuplicateGroup] = []
    unique_records: list = []
    duplicate_indices: set[int] = set()

    # Pass 1: Kanonik kimlik bazlı tekrar tespiti
    for i, record in enumerate(records):
        try:
            source, rec_id = _extract_record_id(record)
        except ValueError as e:
            logger.warning(f"Kayıt {i} atlandı: {e}")
            continue

        key = (source, rec_id)

        if key in seen_ids:
            # Aynı kaynak + aynı ID → kesin tekrar
            duplicate_indices.add(i)
            # En son grubu bul ve duplicate olarak ekle
            for group in groups:
                if group.canonical_id == rec_id and group.canonical_source == source:
                    group.duplicates.append(_record_to_dict(record))
                    break
            continue

        # DOI kontrolü
        doi = _extract_doi(record)
        if doi and doi in seen_dois:
            duplicate_indices.add(i)
            original_idx = seen_dois[doi]
            original = records[original_idx]
            orig_source, orig_id = _extract_record_id(original)

            # Mevcut grubu bul veya oluştur
            existing_group = None
            for g in groups:
                if g.canonical_id == orig_id and g.canonical_source == orig_source:
                    existing_group = g
                    break

            if existing_group:
                existing_group.duplicates.append(_record_to_dict(record))
                existing_group.match_reason = "doi"
            else:
                groups.append(DuplicateGroup(
                    canonical_id=orig_id,
                    canonical_source=orig_source,
                    duplicates=[_record_to_dict(record)],
                    match_reason="doi",
                    confidence=1.0,
                ))
            continue

        # Yeni unique kayıt
        seen_ids.add(key)
        if doi:
            seen_dois[doi] = i
        unique_records.append(record)

    # Pass 2: Fuzzy matching (sadece unique kayıtlar arasında)
    cross_source_count = 0

    if HAS_RAPIDFUZZ and len(unique_records) > 1:
        to_remove: set[int] = set()  # unique_records içindeki indeksler

        for i in range(len(unique_records)):
            if i in to_remove:
                continue

            rec_i = unique_records[i]
            title_i = _extract_title(rec_i)
            authors_i = _extract_authors(rec_i)
            year_i = _extract_year(rec_i)
            source_i, id_i = _extract_record_id(rec_i)

            if not title_i:
                continue

            for j in range(i + 1, len(unique_records)):
                if j in to_remove:
                    continue

                rec_j = unique_records[j]
                title_j = _extract_title(rec_j)
                authors_j = _extract_authors(rec_j)
                year_j = _extract_year(rec_j)
                source_j, id_j = _extract_record_id(rec_j)

                if not title_j:
                    continue

                # Yıl kontrolü
                if year_i is not None and year_j is not None:
                    if source_i == source_j:
                        max_diff = YEAR_TOLERANCE
                    else:
                        max_diff = YEAR_TOLERANCE_CROSS_SOURCE
                    if abs(year_i - year_j) > max_diff:
                        continue

                # Başlık benzerliği
                similarity = _title_similarity(title_i, title_j)

                # Aynı kaynak: yüksek eşik + yazar paylaşımı şart
                if source_i == source_j:
                    if similarity >= TITLE_SIMILARITY_HIGH and _share_author(
                        authors_i, authors_j
                    ):
                        # Tekrar
                        to_remove.add(j)
                        groups.append(DuplicateGroup(
                            canonical_id=id_i,
                            canonical_source=source_i,
                            duplicates=[_record_to_dict(rec_j)],
                            match_reason="fuzzy_title_author",
                            confidence=similarity / 100.0,
                        ))

                # Karma kaynak (Tezara ↔ DergiPark): flag, sil değil
                else:
                    if (
                        flag_cross_source
                        and similarity >= TITLE_SIMILARITY_MEDIUM
                        and _share_author(authors_i, authors_j)
                    ):
                        cross_source_count += 1
                        groups.append(DuplicateGroup(
                            canonical_id=id_i,
                            canonical_source=source_i,
                            duplicates=[_record_to_dict(rec_j)],
                            match_reason="cross_source_link",
                            confidence=similarity / 100.0,
                        ))
                        # Silinmez — sadece raporlanır

        # Fuzzy ile bulunan tekrarları çıkar
        unique_records = [
            r for i, r in enumerate(unique_records) if i not in to_remove
        ]
        duplicate_indices.update(to_remove)

    report = DeduplicationReport(
        total_input=len(records),
        unique_count=len(unique_records),
        duplicate_count=len(records) - len(unique_records),
        cross_source_links=cross_source_count,
        groups=groups,
    )

    logger.info(
        f"Tekrar tespiti tamamlandı: "
        f"{report.total_input} giriş → "
        f"{report.unique_count} unique, "
        f"{report.duplicate_count} tekrar silindi, "
        f"{report.cross_source_links} muhtemel karma kaynak ilişkisi flag'lendi."
    )

    return unique_records, report


def _record_to_dict(record: Any) -> dict[str, Any]:
    """Bir kaydı dict'e çevirir (rapor için)."""
    if hasattr(record, "to_dict"):
        return record.to_dict()
    if hasattr(record, "__dict__"):
        return {k: v for k, v in record.__dict__.items() if not k.startswith("_")}
    return {"repr": repr(record)}


def deduplicate_by_doi_only(records: list) -> tuple[list, int]:
    """Sadece DOI bazlı kesin tekrar tespiti (hızlı versiyon).

    Fuzzy matching yapmaz, sadece DOI eşleşmesini kontrol eder.

    Returns:
        (unique_records, removed_count)
    """
    seen_dois: set[str] = set()
    unique = []
    removed = 0

    for record in records:
        doi = _extract_doi(record)
        if doi:
            if doi in seen_dois:
                removed += 1
                continue
            seen_dois.add(doi)
        unique.append(record)

    return unique, removed
