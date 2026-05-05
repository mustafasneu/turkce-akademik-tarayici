"""
Türkçe Akademik Tarayıcı — Atıf Çıktısı

Bu modül Tezara tezleri için BibTeX, CSL-JSON, RIS, APA7 ve Chicago
formatlarında atıf üretir.

ÖNEMLİ: DergiPark için bu modülü KULLANMAYIN. DergiPark'ın resmi
BibTeX/RIS endpoint'leri vardır (bkz: dergipark/citation_fetch.py).
Bu modül DergiPark'ın atıf üretimine müdahale etmez.

Halüsinasyon-Sıfır Prensibi:
- Atıf metni yalnızca ThesisMetadata içindeki gerçek alanlardan üretilir
- Eksik alan (None) varsa, o alan atıfta yer almaz (uydurma yok)
- Tüm atıflar kanonik kaynak URL'i içerir (Tezara linki)

BibTeX entry türleri:
- "Doktora" → @phdthesis
- "Yüksek Lisans" → @mastersthesis
- "Tıpta Uzmanlık" / "Sanatta Yeterlik" / "Diş Hekimliği Uzmanlık" / vb.
  → @phdthesis (en yakın eşleşme)
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)


# Tez türü → BibTeX entry türü eşleşmesi
THESIS_TYPE_TO_BIBTEX = {
    "Doktora": "phdthesis",
    "Yüksek Lisans": "mastersthesis",
    "Tıpta Uzmanlık": "phdthesis",
    "Diş Hekimliği Uzmanlık": "phdthesis",
    "Sanatta Yeterlik": "phdthesis",
    "Eczacılık Uzmanlık": "phdthesis",
}

# Tez türü → CSL-JSON type eşleşmesi
THESIS_TYPE_TO_CSL = {
    "Doktora": "thesis",
    "Yüksek Lisans": "thesis",
    "Tıpta Uzmanlık": "thesis",
    "Diş Hekimliği Uzmanlık": "thesis",
    "Sanatta Yeterlik": "thesis",
    "Eczacılık Uzmanlık": "thesis",
}

# Tez türü → APA7'de gösterilecek metin
THESIS_TYPE_TO_APA = {
    "Doktora": "Doktora tezi",
    "Yüksek Lisans": "Yüksek lisans tezi",
    "Tıpta Uzmanlık": "Tıpta uzmanlık tezi",
    "Diş Hekimliği Uzmanlık": "Diş hekimliği uzmanlık tezi",
    "Sanatta Yeterlik": "Sanatta yeterlik tezi",
    "Eczacılık Uzmanlık": "Eczacılık uzmanlık tezi",
}


def _format_author_for_bibtex(yazar: str) -> str:
    """BibTeX yazar formatı: 'Soyad, Ad' veya 'Ad Soyad'.

    Tezara çoğunlukla 'AD SOYAD' formatında verir (büyük harf).
    BibTeX uyumlu hale getirmek için son kelimeyi soyad sayarız.
    """
    parts = yazar.strip().split()
    if len(parts) == 1:
        return parts[0]
    # Son kelime soyad, geri kalan ad
    soyad = parts[-1]
    ad = " ".join(parts[:-1])
    return f"{soyad}, {ad}"


def _format_author_for_apa(yazar: str) -> str:
    """APA7 yazar formatı: 'Soyad, A.' (ad ilk harfi).

    Tezara: 'FETHİ GÜNGÖR' → 'Güngör, F.'
    """
    parts = yazar.strip().split()
    if len(parts) == 1:
        return parts[0].title()
    soyad = parts[-1].title()
    # Tüm ad parçaları için ilk harf
    initials = ".".join(p[0].upper() for p in parts[:-1] if p)
    return f"{soyad}, {initials}." if initials else soyad


def _make_citation_key(yazar: Optional[str], yil: Optional[int], tez_no: str) -> str:
    """BibTeX citation key: 'YazarSoyadYilTezno'

    Örn: Güngör2004_146683
    """
    if yazar:
        soyad = yazar.strip().split()[-1]
        # ASCII'e dönüştür (BibTeX uyumluluğu için)
        soyad = re.sub(r"[^A-Za-z]", "", _to_ascii(soyad)) or "Anonim"
    else:
        soyad = "Anonim"
    yil_str = str(yil) if yil else "ND"
    return f"{soyad}{yil_str}_{tez_no}"


def _to_ascii(text: str) -> str:
    """Türkçe karakterleri ASCII karşılıklarına dönüştürür.

    BibTeX citation key'leri için gerekli (Türkçe karakterler bazı
    araçlarda sorun çıkarır).
    """
    mapping = {
        "ç": "c", "Ç": "C",
        "ğ": "g", "Ğ": "G",
        "ı": "i", "İ": "I",
        "ö": "o", "Ö": "O",
        "ş": "s", "Ş": "S",
        "ü": "u", "Ü": "U",
    }
    for tr, ascii_char in mapping.items():
        text = text.replace(tr, ascii_char)
    return text


def _escape_bibtex(text: Optional[str]) -> str:
    """BibTeX için özel karakterleri escape eder."""
    if not text:
        return ""
    # BibTeX'te {, }, %, $, &, #, _, ^, ~ özel
    replacements = {
        "\\": "\\textbackslash ",
        "{": "\\{",
        "}": "\\}",
        "%": "\\%",
        "$": "\\$",
        "&": "\\&",
        "#": "\\#",
        "_": "\\_",
    }
    result = text
    for char, replacement in replacements.items():
        result = result.replace(char, replacement)
    return result


def thesis_to_bibtex(metadata) -> str:
    """ThesisMetadata → BibTeX entry.

    Args:
        metadata: tezara.thesis_detail.ThesisMetadata objesi

    Returns:
        BibTeX entry string'i
    """
    entry_type = THESIS_TYPE_TO_BIBTEX.get(metadata.tez_turu or "", "phdthesis")
    key = _make_citation_key(metadata.yazar, metadata.yil, metadata.tez_no)

    fields: list[tuple[str, str]] = []

    # Yazar
    if metadata.yazar:
        author_formatted = _format_author_for_bibtex(metadata.yazar)
        fields.append(("author", _escape_bibtex(author_formatted)))

    # Başlık (TR öncelikli)
    title = metadata.baslik_tr or metadata.baslik_en
    if title:
        fields.append(("title", _escape_bibtex(title)))

    # Üniversite (school = okul, BibTeX standart alanı)
    if metadata.universite:
        fields.append(("school", _escape_bibtex(metadata.universite)))

    # Yıl
    if metadata.yil:
        fields.append(("year", str(metadata.yil)))

    # Adres / şehir (Türkiye)
    fields.append(("address", "Türkiye"))

    # Tip (BibTeX 'type' alanı, Doktora/Yüksek Lisans bilgisi)
    if metadata.tez_turu:
        fields.append(("type", _escape_bibtex(metadata.tez_turu)))

    # Sayfa sayısı
    if metadata.sayfa_sayisi:
        fields.append(("pages", str(metadata.sayfa_sayisi)))

    # Anahtar kelimeler
    if metadata.anahtar_kelimeler:
        kw = ", ".join(metadata.anahtar_kelimeler)
        fields.append(("keywords", _escape_bibtex(kw)))

    # Dil
    if metadata.dil:
        fields.append(("language", _escape_bibtex(metadata.dil)))

    # Not / abstract
    if metadata.ozet_tr:
        # Özeti kısalt (çok uzunsa BibTeX hantal olur)
        summary = metadata.ozet_tr[:500] + "..." if len(metadata.ozet_tr) > 500 else metadata.ozet_tr
        fields.append(("abstract", _escape_bibtex(summary)))

    # URL (kanonik kaynak)
    fields.append(("url", metadata.source_url))

    # Note: Danışman bilgisi
    if metadata.danismanlar:
        advisors = "; ".join(metadata.danismanlar)
        fields.append(("note", f"Danışman(lar): {_escape_bibtex(advisors)}"))

    # Format
    field_lines = ",\n".join(f"  {name} = {{{value}}}" for name, value in fields)
    return f"@{entry_type}{{{key},\n{field_lines}\n}}\n"


def thesis_to_csl_json(metadata) -> dict[str, Any]:
    """ThesisMetadata → CSL-JSON entry (Pandoc, citeproc için).

    CSL-JSON spesifikasyonu:
    https://citeproc-js.readthedocs.io/en/latest/csl-json/markup.html
    """
    csl_type = THESIS_TYPE_TO_CSL.get(metadata.tez_turu or "", "thesis")

    entry: dict[str, Any] = {
        "id": _make_citation_key(metadata.yazar, metadata.yil, metadata.tez_no),
        "type": csl_type,
        "URL": metadata.source_url,
    }

    # Yazar
    if metadata.yazar:
        parts = metadata.yazar.strip().split()
        if len(parts) >= 2:
            entry["author"] = [{
                "family": parts[-1].title(),
                "given": " ".join(p.title() for p in parts[:-1]),
            }]
        else:
            entry["author"] = [{"literal": metadata.yazar.title()}]

    # Başlık
    title = metadata.baslik_tr or metadata.baslik_en
    if title:
        entry["title"] = title

    # Yıl
    if metadata.yil:
        entry["issued"] = {"date-parts": [[metadata.yil]]}

    # Üniversite (publisher)
    if metadata.universite:
        entry["publisher"] = metadata.universite
        entry["publisher-place"] = "Türkiye"

    # Tez türü (genre)
    if metadata.tez_turu:
        entry["genre"] = metadata.tez_turu

    # Sayfa sayısı
    if metadata.sayfa_sayisi:
        entry["number-of-pages"] = str(metadata.sayfa_sayisi)

    # Anahtar kelimeler
    if metadata.anahtar_kelimeler:
        entry["keyword"] = ", ".join(metadata.anahtar_kelimeler)

    # Dil
    if metadata.dil:
        # ISO 639-1 dönüşümü
        lang_map = {
            "Türkçe": "tr", "İngilizce": "en", "Almanca": "de",
            "Fransızca": "fr", "Arapça": "ar", "Rusça": "ru",
        }
        entry["language"] = lang_map.get(metadata.dil, metadata.dil.lower())

    # Özet
    if metadata.ozet_tr:
        entry["abstract"] = metadata.ozet_tr[:1000]

    # Not (danışman)
    if metadata.danismanlar:
        entry["note"] = f"Danışman(lar): {'; '.join(metadata.danismanlar)}"

    return entry


def thesis_to_ris(metadata) -> str:
    """ThesisMetadata → RIS format (EndNote için).

    RIS spesifikasyonu:
    https://en.wikipedia.org/wiki/RIS_(file_format)
    """
    lines: list[str] = []

    # TY: Type of reference (THES = Thesis)
    lines.append("TY  - THES")

    # AU: Author (LastName, FirstName)
    if metadata.yazar:
        author = _format_author_for_bibtex(metadata.yazar)
        lines.append(f"AU  - {author}")

    # TI: Title (TR)
    if metadata.baslik_tr:
        lines.append(f"TI  - {metadata.baslik_tr}")

    # T2: Translated title (EN)
    if metadata.baslik_en:
        lines.append(f"T2  - {metadata.baslik_en}")

    # PY: Publication year
    if metadata.yil:
        lines.append(f"PY  - {metadata.yil}")
        lines.append(f"Y1  - {metadata.yil}///")

    # PB: Publisher (university)
    if metadata.universite:
        lines.append(f"PB  - {metadata.universite}")

    # CY: City (Türkiye)
    lines.append("CY  - Türkiye")

    # M3: Type of work (Doktora / Yüksek Lisans)
    if metadata.tez_turu:
        lines.append(f"M3  - {metadata.tez_turu}")

    # SP: Start page (toplam sayfa sayısı için)
    if metadata.sayfa_sayisi:
        lines.append(f"SP  - {metadata.sayfa_sayisi}")

    # KW: Keywords (her biri ayrı satır)
    for kw in metadata.anahtar_kelimeler or []:
        lines.append(f"KW  - {kw}")

    # LA: Language
    if metadata.dil:
        lines.append(f"LA  - {metadata.dil}")

    # AB: Abstract
    if metadata.ozet_tr:
        lines.append(f"AB  - {metadata.ozet_tr[:2000]}")

    # UR: URL (kanonik kaynak)
    lines.append(f"UR  - {metadata.source_url}")

    # N1: Note (danışman)
    if metadata.danismanlar:
        lines.append(f"N1  - Danışman(lar): {'; '.join(metadata.danismanlar)}")

    # ER: End of reference
    lines.append("ER  - ")

    return "\n".join(lines) + "\n"


def thesis_to_apa7(metadata) -> str:
    """ThesisMetadata → APA7 metin formatı (Türkçe).

    APA7 tez formatı:
    Yazar, A. A. (Yıl). Başlık (Tez türü). Üniversite Adı, Şehir.
    https://kanonik.url

    Örnek:
    Güngör, F. (2004). SSCB sonrası dönemde Batı Kafkasya'da sosyal yapı
    ve değişme [Doktora tezi]. İstanbul Üniversitesi.
    https://tezara.org/theses/146683
    """
    parts: list[str] = []

    # Yazar
    if metadata.yazar:
        author_apa = _format_author_for_apa(metadata.yazar)
        parts.append(author_apa)
    else:
        parts.append("[Yazar belirtilmemiş]")

    # Yıl
    yil_str = f"({metadata.yil})" if metadata.yil else "(t.y.)"  # tarihi yok
    parts.append(yil_str)

    # Başlık + tez türü
    title = metadata.baslik_tr or metadata.baslik_en or "[Başlık belirtilmemiş]"
    tez_turu_apa = THESIS_TYPE_TO_APA.get(metadata.tez_turu or "", "Tez")
    title_part = f"{title} [{tez_turu_apa}]"
    parts.append(title_part)

    # Üniversite
    if metadata.universite:
        parts.append(metadata.universite)

    # Yapısı: Yazar (Yıl). Başlık [Tür]. Üniversite. URL
    citation = f"{parts[0]} {parts[1]}. {parts[2]}."
    if len(parts) > 3:
        citation += f" {parts[3]}."
    citation += f" {metadata.source_url}"

    return citation


def thesis_to_chicago(metadata) -> str:
    """ThesisMetadata → Chicago notes-bibliography stili.

    Format: Yazar Adı, "Başlık" (Tür Tezi, Üniversite, Yıl), URL.
    """
    parts: list[str] = []

    # Yazar (Ad Soyad sırası — Chicago notes stili)
    if metadata.yazar:
        # Tezara: 'AD SOYAD' → 'Ad Soyad'
        yazar_chicago = " ".join(p.title() for p in metadata.yazar.split())
        parts.append(yazar_chicago)
    else:
        parts.append("[Yazar belirtilmemiş]")

    # Başlık (tırnak içinde, italik yerine)
    title = metadata.baslik_tr or metadata.baslik_en or "[Başlık belirtilmemiş]"
    parts.append(f'"{title}"')

    # Tür + üniversite + yıl (parantez içinde)
    paren_parts: list[str] = []
    if metadata.tez_turu:
        paren_parts.append(f"{metadata.tez_turu} Tezi")
    if metadata.universite:
        paren_parts.append(metadata.universite)
    if metadata.yil:
        paren_parts.append(str(metadata.yil))

    if paren_parts:
        paren_str = f"({', '.join(paren_parts)})"
        parts.append(paren_str)

    citation = ", ".join(parts) + f", {metadata.source_url}."
    return citation


# ─── Toplu çıktı fonksiyonları ───


def export_bibtex(
    metadatas: list,
    output_path: str | Path,
) -> int:
    """Birden fazla tezin BibTeX'ini tek dosyaya yazar.

    Returns:
        Yazılan kayıt sayısı
    """
    entries = [thesis_to_bibtex(m) for m in metadatas]
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(entries), encoding="utf-8")
    logger.info(f"BibTeX kaydedildi: {path} ({len(entries)} kayıt)")
    return len(entries)


def export_csl_json(
    metadatas: list,
    output_path: str | Path,
) -> int:
    """Birden fazla tezin CSL-JSON'ını tek dosyaya yazar."""
    entries = [thesis_to_csl_json(m) for m in metadatas]
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(entries, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info(f"CSL-JSON kaydedildi: {path} ({len(entries)} kayıt)")
    return len(entries)


def export_ris(
    metadatas: list,
    output_path: str | Path,
) -> int:
    """Birden fazla tezin RIS'ini tek dosyaya yazar."""
    entries = [thesis_to_ris(m) for m in metadatas]
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(entries), encoding="utf-8")
    logger.info(f"RIS kaydedildi: {path} ({len(entries)} kayıt)")
    return len(entries)


def export_apa7_list(
    metadatas: list,
    output_path: str | Path,
    sort_by_author: bool = True,
) -> int:
    """Birden fazla tezi APA7 metin listesi olarak yazar."""
    citations = [thesis_to_apa7(m) for m in metadatas]
    if sort_by_author:
        citations = sorted(citations)

    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n\n".join(citations), encoding="utf-8")
    logger.info(f"APA7 listesi kaydedildi: {path} ({len(citations)} kayıt)")
    return len(citations)


def export_chicago_list(
    metadatas: list,
    output_path: str | Path,
    sort_by_author: bool = True,
) -> int:
    """Birden fazla tezi Chicago metin listesi olarak yazar."""
    citations = [thesis_to_chicago(m) for m in metadatas]
    if sort_by_author:
        citations = sorted(citations)

    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n\n".join(citations), encoding="utf-8")
    logger.info(f"Chicago listesi kaydedildi: {path} ({len(citations)} kayıt)")
    return len(citations)


def export_all_formats(
    metadatas: list,
    output_dir: str | Path,
    base_name: str = "tezler",
) -> dict[str, int]:
    """Tüm formatları tek seferde dışa aktarır.

    Returns:
        Format adı → yazılan kayıt sayısı sözlüğü
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    counts = {
        "bibtex": export_bibtex(metadatas, output_dir / f"{base_name}.bib"),
        "csl_json": export_csl_json(metadatas, output_dir / f"{base_name}.json"),
        "ris": export_ris(metadatas, output_dir / f"{base_name}.ris"),
        "apa7": export_apa7_list(metadatas, output_dir / f"{base_name}_apa7.txt"),
        "chicago": export_chicago_list(metadatas, output_dir / f"{base_name}_chicago.txt"),
    }
    return counts
