"""
Tezara — Gelişmiş Filtreli Arama

URL pattern: tezara.org/search?q={kelime}&languages=...&thesis-types=...

Halüsinasyon-Sıfır Prensibi:
- Arama sonuç listesi HTML'den parse edilir
- Her sonuç için tez_no kanonik kimliktir
- Sonuç sayfasında bulunan TÜM alanlar parse edilir; bulunmayan alanlar None
- Dolayısıyla detay fetch'i ŞART DEĞİL (önemli performans avantajı)

Tezara Önemli Bilgileri:
- Arama sayfası SSR (server-side rendered) — JavaScript gerekmez
- Sayfa başına 20 sonuç (sabit)
- Toplam tez sayısı sayfanın başında "Eşleşen: N" formatında
- Pagination linki HTML'de "Sonraki" / "Sonuncu" olarak görünür
"""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from typing import Iterator, Optional
from urllib.parse import urlencode, urljoin

from bs4 import BeautifulSoup

from shared.http_client import (
    FetchResult,
    RespectfulHttpClient,
    get_default_client,
)

logger = logging.getLogger(__name__)


# Tezara'nın desteklediği tez türleri
THESIS_TYPES = {
    "Doktora",
    "Yüksek Lisans",
    "Tıpta Uzmanlık",
    "Sanatta Yeterlik",
    "Diş Hekimliği Uzmanlık",
    "Eczacılık Uzmanlık",
}


@dataclass
class TezaraSearchFilters:
    """Tezara arama filtreleri.

    Tüm alanlar opsiyonel. Çoklu değerler liste olarak verilir.
    """

    # Anahtar kelime (başlık + özet üzerinde arama)
    q: Optional[str] = None

    # Tez türleri (örn: ["Doktora", "Yüksek Lisans"])
    thesis_types: list[str] = field(default_factory=list)

    # Diller (örn: ["Türkçe", "İngilizce"])
    languages: list[str] = field(default_factory=list)

    # Üniversiteler (tam ad, örn: ["İstanbul Üniversitesi"])
    universities: list[str] = field(default_factory=list)

    # Konular (örn: ["Sosyoloji", "Bilgisayar Mühendisliği"])
    subjects: list[str] = field(default_factory=list)

    # Yıl aralığı (Tezara doğrudan desteklemiyor, post-filtre uygulanır)
    year_min: Optional[int] = None
    year_max: Optional[int] = None

    # Gelişmiş arama modu
    advanced: bool = True

    def to_query_params(self) -> dict[str, str]:
        """Filtreleri URL query parametrelerine çevirir."""
        params: dict[str, str] = {}

        if self.q:
            params["q"] = self.q

        if self.thesis_types:
            params["thesis-types"] = ",".join(self.thesis_types)

        if self.languages:
            params["languages"] = ",".join(self.languages)

        if self.universities:
            params["universities"] = ",".join(self.universities)

        if self.subjects:
            params["subjects"] = ",".join(self.subjects)

        if self.advanced:
            params["advanced"] = "true"

        return params

    def to_url(self, base: str = "https://tezara.org") -> str:
        """Filtrelerden tam arama URL'i üretir."""
        params = self.to_query_params()
        return f"{base}/search?{urlencode(params)}"


@dataclass
class TezaraSearchResult:
    """Bir arama sonucu satırı.

    Halüsinasyon-Sıfır: Tüm alanlar HTML listesinden gelir, bulunamazsa
    None / boş liste döner.
    """

    tez_no: str
    source_url: str

    # Liste sayfasında görünen alanlar
    yazar: Optional[str] = None
    baslik_tr: Optional[str] = None
    baslik_en: Optional[str] = None
    tez_turu: Optional[str] = None
    yil: Optional[int] = None
    dil: Optional[str] = None
    universite: Optional[str] = None
    ana_bilim_dali: Optional[str] = None
    konular: list[str] = field(default_factory=list)
    danismanlar: list[str] = field(default_factory=list)

    # Audit
    fetched_at: Optional[str] = None
    page_number: Optional[int] = None
    page_url: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


class TezaraSearch:
    """Tezara'da gelişmiş filtreli arama yapar.

    Kullanım:
        search = TezaraSearch()
        filters = TezaraSearchFilters(
            q="iklim adaleti",
            thesis_types=["Doktora"],
            year_min=2015,
            year_max=2024,
        )
        results = list(search.search_all(filters, max_results=200))
    """

    BASE_URL = "https://tezara.org"
    PER_PAGE = 20  # Tezara sabit

    def __init__(
        self,
        client: Optional[RespectfulHttpClient] = None,
        max_pages: int = 100,
    ):
        self.client = client or get_default_client()
        self.max_pages = max_pages  # Güvenlik üst limiti

    @staticmethod
    def _extract_tez_no_from_href(href: str) -> Optional[str]:
        """`/theses/146683` gibi linklerden tez_no çıkarır."""
        match = re.search(r"/theses/(\d+)", href)
        return match.group(1) if match else None

    @staticmethod
    def _extract_total_count(soup: BeautifulSoup) -> Optional[int]:
        """Sayfanın başındaki 'Eşleşen: 955,996' bilgisinden toplam
        sayıyı çıkarır."""
        # Tezara'da bu bilgi metin içinde geçiyor, regex ile tarayalım
        full_text = soup.get_text(separator=" ")
        match = re.search(r"Eşleşen[:\s]+([\d,\.]+)", full_text)
        if match:
            num_str = match.group(1).replace(",", "").replace(".", "")
            try:
                return int(num_str)
            except ValueError:
                return None
        return None

    @staticmethod
    def _extract_int(text: Optional[str]) -> Optional[int]:
        """Metinden ilk integer'ı çıkarır."""
        if text is None:
            return None
        match = re.search(r"\d+", text)
        if match:
            try:
                return int(match.group())
            except ValueError:
                return None
        return None

    def _parse_search_result_item(
        self,
        container,
        page_url: str,
        page_number: int,
        fetched_at: str,
    ) -> Optional[TezaraSearchResult]:
        """Tek bir arama sonucu satırını parse eder.

        Tezara HTML yapısı (numaralı liste içinde):
            <li>
              <a href="/theses/968796">Tez No 968796</a>
              <a href="/theses/968796">Başlık TR</a>
              "Başlık EN"
              "YAZAR ADI"
              "Tez Türü"
              <img alt="Dil"> "Dil"
              "2025"
              <a href="/subjects/...">Konu</a>
              <a href="/universities/...">Üniversite</a>
              "Ana Bilim Dalı"
              "Danışman(lar)"
            </li>
        """
        # 1) tez_no — ilk /theses/{N} linkinden
        tez_no: Optional[str] = None
        title_link = None
        for a in container.find_all("a", href=True):
            no = self._extract_tez_no_from_href(a["href"])
            if no:
                tez_no = no
                # Başlık tipik olarak ikinci /theses/ linkidir (ilki "Tez No N")
                if title_link is None and a.get_text(strip=True).lower().startswith("tez no"):
                    continue  # ilk link "Tez No N" etiketi
                if title_link is None:
                    title_link = a
                    break
        if not tez_no:
            return None

        # 2) Başlık (TR) — title_link'in metni
        baslik_tr: Optional[str] = None
        if title_link:
            baslik_tr = title_link.get_text(strip=True) or None

        # Eğer title_link bulunamadıysa, ilk uzun bağlantıyı dene
        if not baslik_tr:
            for a in container.find_all("a", href=True):
                if "/theses/" in a["href"]:
                    text = a.get_text(strip=True)
                    if text and not text.lower().startswith("tez no"):
                        baslik_tr = text
                        break

        # 3) Konular — /subjects/ linkleri
        konular: list[str] = []
        for a in container.find_all("a", href=True):
            if "/subjects/" in a["href"]:
                konu = a.get_text(strip=True)
                if konu and konu not in konular:
                    konular.append(konu)

        # 4) Üniversite — /universities/ linki
        universite: Optional[str] = None
        for a in container.find_all("a", href=True):
            if "/universities/" in a["href"]:
                universite = a.get_text(strip=True) or None
                break

        # 5) Diğer alanlar (yazar, tez türü, yıl, dil, ABD, danışmanlar)
        # bu alanlar plain text olarak <li> içine serpilmiş durumda.
        # Tezara'nın yapısı: linkler dışındaki text node'ları sırayla:
        #   [Başlık EN, YAZAR, Tez Türü, Dil, Yıl, ABD, Danışman1, Danışman2...]
        text_segments: list[str] = []
        for descendant in container.descendants:
            if hasattr(descendant, "name") and descendant.name is not None:
                continue  # tag, atla
            text = str(descendant).strip()
            if text and len(text) > 1:  # tek karakter/whitespace atla
                text_segments.append(text)

        # text_segments'i temizle — link içeriklerini ve "Tez No N" gibi
        # zaten link olan parçaları atla
        clean_segments: list[str] = []
        skip_next_no = False
        for seg in text_segments:
            if seg.lower().startswith("tez no"):
                skip_next_no = True
                continue
            if skip_next_no and seg.isdigit():
                skip_next_no = False
                continue
            # Başlık TR ve konular ve üniversite zaten link, ama
            # text_segments'e link metni de geliyor; onları atla
            if baslik_tr and seg == baslik_tr:
                continue
            if universite and seg == universite:
                continue
            if seg in konular:
                continue
            clean_segments.append(seg)

        # Şimdi clean_segments tipik olarak:
        # [Başlık EN, YAZAR, Tez Türü, "Dil" (img alt), Dil, Yıl, ABD,
        #  Danışman1, Danışman2...]
        # Bazı parçalar tekrar edebilir (img alt + text). Set yerine
        # sıralı tekilleştirme yapalım:
        seen: set[str] = set()
        deduped: list[str] = []
        for seg in clean_segments:
            if seg not in seen:
                seen.add(seg)
                deduped.append(seg)

        # Heuristic ayrıştırma:
        # - Yıl: 4 haneli rakam (1900-2099)
        # - Tez türü: THESIS_TYPES setinde
        # - Dil: bir kelime, başlık vb. değil — yıl ile tez türü
        #   arasındaysa muhtemelen dil
        # - Yazar: tipik olarak tüm büyük harf (Türkçe karakterler dahil)
        baslik_en: Optional[str] = None
        yazar: Optional[str] = None
        tez_turu: Optional[str] = None
        yil: Optional[int] = None
        dil: Optional[str] = None
        ana_bilim_dali: Optional[str] = None
        danismanlar: list[str] = []

        # İlk pass: belirgin alanları yakala
        remaining: list[str] = []
        for seg in deduped:
            if tez_turu is None and seg in THESIS_TYPES:
                tez_turu = seg
                continue
            year_match = re.fullmatch(r"(19|20)\d{2}", seg)
            if yil is None and year_match:
                yil = int(seg)
                continue
            remaining.append(seg)

        # İkinci pass: kalan parçalar arasında sıralı tahmin
        # Tezara sırası: [Başlık EN, YAZAR, Dil, ABD, Danışman1, ...]
        # YAZAR tipik olarak çok-büyük-harf
        for i, seg in enumerate(remaining):
            # Yazar tespiti: tüm karakterleri büyük (Türkçe dahil) ve
            # birden fazla kelime
            if (
                yazar is None
                and seg.upper() == seg
                and len(seg) > 3
                and " " in seg
                and not any(ch.isdigit() for ch in seg)
            ):
                yazar = seg
                continue

            # Başlık EN: yazar bulunmadan önce gelen, büyük harf değil,
            # yeterince uzun
            if (
                baslik_en is None
                and yazar is None
                and len(seg) > 20
                and seg.upper() != seg
            ):
                baslik_en = seg
                continue

            # Dil: tek kelime, başında harf
            if (
                dil is None
                and yazar is not None  # yazardan sonra geliyor
                and tez_turu is not None  # tez_turundan sonra
                and len(seg.split()) <= 2
                and seg[0].isalpha()
                and len(seg) < 20
            ):
                # Yaygın diller listesi ile çapraz kontrol
                if seg in {
                    "Türkçe", "İngilizce", "Almanca", "Fransızca",
                    "İspanyolca", "Arapça", "Farsça", "Rusça", "Çince",
                    "Japonca", "İtalyanca", "Portekizce", "Kırgızca",
                    "Azerice", "Özbekçe", "Kazakça", "Tatarca",
                    "Osmanlıca", "Kürtçe", "Macarca",
                }:
                    dil = seg
                    continue

            # ABD: dilden sonra, "Ana Bilim Dalı" veya "Ana Sanat Dalı" içerir
            if ana_bilim_dali is None and (
                "Ana Bilim Dalı" in seg or "Ana Sanat Dalı" in seg
            ):
                ana_bilim_dali = seg
                continue

            # Danışman: ABD'den sonra ve "DR." / "PROF." / "DOÇ." içerir
            if ana_bilim_dali is not None and re.search(
                r"\b(PROF|DOÇ|DR|YRD|ÖĞR)\.?", seg, re.IGNORECASE
            ):
                if seg not in danismanlar:
                    danismanlar.append(seg)
                continue

        return TezaraSearchResult(
            tez_no=tez_no,
            source_url=urljoin(self.BASE_URL, f"/theses/{tez_no}"),
            yazar=yazar,
            baslik_tr=baslik_tr,
            baslik_en=baslik_en,
            tez_turu=tez_turu,
            yil=yil,
            dil=dil,
            universite=universite,
            ana_bilim_dali=ana_bilim_dali,
            konular=konular,
            danismanlar=danismanlar,
            fetched_at=fetched_at,
            page_number=page_number,
            page_url=page_url,
        )

    def _parse_search_page(
        self,
        html: str,
        page_url: str,
        page_number: int,
        fetched_at: str,
    ) -> tuple[list[TezaraSearchResult], Optional[int], Optional[str]]:
        """Tek bir arama sonuç sayfasını parse eder.

        Returns:
            (results, total_count, next_page_url)
        """
        soup = BeautifulSoup(html, "lxml")
        results: list[TezaraSearchResult] = []

        # Toplam sonuç sayısı
        total = self._extract_total_count(soup)

        # Sonuç container'larını bul — Tezara <ol> > <li> yapısı kullanıyor
        # Her li içinde /theses/{N} linki var
        candidates = soup.find_all("li")
        for li in candidates:
            # /theses/ linki var mı kontrol et
            has_thesis_link = any(
                "/theses/" in a.get("href", "")
                for a in li.find_all("a", href=True)
            )
            if not has_thesis_link:
                continue

            result = self._parse_search_result_item(
                li, page_url, page_number, fetched_at
            )
            if result:
                results.append(result)

        # "Sonraki" sayfa linki var mı? Pagination yapısını incele
        next_url: Optional[str] = None
        for a in soup.find_all("a", href=True):
            text = a.get_text(strip=True).lower()
            if text in {"sonraki", "next", "→"}:
                href = a["href"]
                next_url = urljoin(self.BASE_URL, href)
                break

        return results, total, next_url

    def search_page(
        self,
        filters: TezaraSearchFilters,
        page: int = 1,
    ) -> tuple[list[TezaraSearchResult], Optional[int], Optional[str], FetchResult]:
        """Tek bir arama sayfasını fetch edip parse eder.

        Returns:
            (results, total_count, next_page_url, fetch_result)
        """
        params = filters.to_query_params()
        if page > 1:
            params["page"] = str(page)

        url = f"{self.BASE_URL}/search?{urlencode(params)}"
        result = self.client.fetch(url)

        if not result.success or result.text is None:
            logger.warning(f"Arama sayfası fetch edilemedi: {result.error}")
            return [], None, None, result

        results, total, next_url = self._parse_search_page(
            result.text, result.url, page, result.fetched_at or ""
        )

        # Yıl filtresi (Tezara URL'de doğrudan desteklemiyor — post-filtre)
        if filters.year_min is not None or filters.year_max is not None:
            filtered = []
            for r in results:
                if r.yil is None:
                    continue  # yıl bilinmeyen tezleri ele
                if filters.year_min is not None and r.yil < filters.year_min:
                    continue
                if filters.year_max is not None and r.yil > filters.year_max:
                    continue
                filtered.append(r)
            results = filtered

        return results, total, next_url, result

    def search_all(
        self,
        filters: TezaraSearchFilters,
        max_results: Optional[int] = None,
    ) -> Iterator[TezaraSearchResult]:
        """Tüm sayfaları gezer, sonuçları yield eder.

        Args:
            filters: Arama filtreleri
            max_results: Maksimum sonuç sayısı (None = sınırsız, ama
                         max_pages limiti yine geçerli)

        Yields:
            TezaraSearchResult — her sonuç ayrı ayrı
        """
        yielded = 0
        page = 1

        while page <= self.max_pages:
            results, total, next_url, _ = self.search_page(filters, page)

            if not results:
                break

            for r in results:
                yield r
                yielded += 1
                if max_results is not None and yielded >= max_results:
                    return

            if not next_url:
                break

            page += 1

        if page > self.max_pages:
            logger.warning(
                f"max_pages limiti ({self.max_pages}) aşıldı. "
                f"Toplu indirme için Tezara'nın kendi 'Tablo İndir' / "
                f"'JSON İndir' özelliğini kullanmayı düşünün."
            )
