"""
Türkçe Akademik Tarayıcı — Ortak HTTP İstemci

Bu modül Tezara ve DergiPark için saygılı (rate-limited), retry'lı,
audit'li HTTP çağrıları sağlar. Tüm scraping bu modülden geçer.

Tasarım Prensipleri:
- Rate limiting: minimum 1.5 saniye gecikme (varsayılan)
- Retry: 3 deneme, exponential backoff
- User-Agent: kim olduğumuzu açıkça belirt (saygılı scraping)
- robots.txt: ihlal etme (URL pattern bazlı kontrol)
- SHA-256 hash: her response'un hash'i audit için döner
- Timeout: 30 saniye (Tezara/DergiPark yavaş olabilir)

Halüsinasyon-Sıfır Açısından:
Bu modül LLM hafızasından hiçbir şey üretmez. Sadece HTTP isteklerini
yapar, response'u olduğu gibi döner. Eğer istek başarısız olursa
None döner — uydurma yapmaz.
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)


# Saygılı scraping için varsayılan ayarlar
DEFAULT_USER_AGENT = (
    "TurkceAkademikTarayici/1.0 "
    "(+https://github.com/mustafasneu/turkce-akademik-tarayici; "
    "academic research; respectful scraping)"
)
DEFAULT_DELAY_SECONDS = 1.5
DEFAULT_TIMEOUT = 30
DEFAULT_MAX_RETRIES = 3

# robots.txt'ye saygı: bu yolları fetch etmeyiz
TEZARA_BLOCKED_PATHS = ["/admin", "/api/internal"]
# DergiPark robots.txt (kontrol: 2026-08-31) /search yollarini TUM
# user-agent'lara kapatiyor. Ayrica arama sayfasi "gercek kisi" dogrulama
# duvarinin arkasinda. Anahtar kelime aramasi icin dergipark/openalex_search.py
# kullanin (OpenAlex API — robots.txt kapsami disinda, resmi makine arayuzu).
DERGIPARK_BLOCKED_PATHS = [
    "/admin",
    "/user/panel",
    "/login",
    "/tr/login",
    "/en/login",
    "/search",
    "/tr/search",
    "/en/search",
]


@dataclass
class FetchResult:
    """HTTP fetch sonucunu temsil eder. Halüsinasyon-sıfır için tüm
    metadata burada."""

    url: str
    status_code: int
    text: Optional[str]
    fetched_at: str  # ISO 8601 timestamp
    content_hash: Optional[str]  # SHA-256
    elapsed_ms: int
    success: bool
    error: Optional[str] = None
    headers: dict = field(default_factory=dict)


class RespectfulHttpClient:
    """Rate-limited, retry'lı, audit'li HTTP istemcisi.

    Kullanım:
        client = RespectfulHttpClient(delay_seconds=2.0)
        result = client.fetch("https://tezara.org/theses/146683")
        if result.success:
            html = result.text
            audit_record = {
                "url": result.url,
                "fetched_at": result.fetched_at,
                "content_hash": result.content_hash,
            }
    """

    def __init__(
        self,
        delay_seconds: float = DEFAULT_DELAY_SECONDS,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: int = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ):
        self.delay_seconds = delay_seconds
        self.timeout = timeout
        self._last_request_time: float = 0.0

        # requests Session + retry stratejisi
        self.session = requests.Session()
        retry = Retry(
            total=max_retries,
            backoff_factor=1.0,  # 1s, 2s, 4s
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "HEAD"],
        )
        adapter = HTTPAdapter(max_retries=retry)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self.session.headers.update({
            "User-Agent": user_agent,
            "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
        })

    def _enforce_rate_limit(self) -> None:
        """İki istek arasında minimum gecikmeyi zorunlu kılar."""
        now = time.monotonic()
        elapsed = now - self._last_request_time
        if elapsed < self.delay_seconds:
            sleep_for = self.delay_seconds - elapsed
            logger.debug(f"Rate limit: {sleep_for:.2f}s bekliyorum")
            time.sleep(sleep_for)
        self._last_request_time = time.monotonic()

    def _check_blocked(self, url: str) -> Optional[str]:
        """robots.txt-benzeri kontrol. Engelli yol varsa hata mesajı
        döner."""
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        path = parsed.path.lower()

        if "tezara.org" in host:
            for blocked in TEZARA_BLOCKED_PATHS:
                if path.startswith(blocked):
                    return f"Tezara'da engelli yol: {blocked}"
        if "dergipark.org.tr" in host:
            for blocked in DERGIPARK_BLOCKED_PATHS:
                if path.startswith(blocked):
                    return f"DergiPark'ta engelli yol: {blocked}"
        return None

    def fetch(
        self,
        url: str,
        params: Optional[dict] = None,
        is_binary: bool = False,
    ) -> FetchResult:
        """Bir URL'i saygılı şekilde fetch eder.

        Args:
            url: Fetch edilecek tam URL
            params: Query string parametreleri (opsiyonel)
            is_binary: True ise text decode edilmez (PDF için)

        Returns:
            FetchResult — başarısızlıkta success=False, text=None
        """
        from datetime import datetime, timezone

        # Engelli yol kontrolü
        blocked_reason = self._check_blocked(url)
        if blocked_reason:
            return FetchResult(
                url=url,
                status_code=0,
                text=None,
                fetched_at=datetime.now(timezone.utc).isoformat(),
                content_hash=None,
                elapsed_ms=0,
                success=False,
                error=f"Engelli yol: {blocked_reason}",
            )

        self._enforce_rate_limit()

        start = time.monotonic()
        fetched_at = datetime.now(timezone.utc).isoformat()

        try:
            response = self.session.get(
                url,
                params=params,
                timeout=self.timeout,
                allow_redirects=True,
            )
            elapsed_ms = int((time.monotonic() - start) * 1000)

            if response.status_code != 200:
                return FetchResult(
                    url=response.url,
                    status_code=response.status_code,
                    text=None,
                    fetched_at=fetched_at,
                    content_hash=None,
                    elapsed_ms=elapsed_ms,
                    success=False,
                    error=f"HTTP {response.status_code}",
                    headers=dict(response.headers),
                )

            content = response.content
            content_hash = hashlib.sha256(content).hexdigest()

            if is_binary:
                # PDF gibi binary için: text yerine content path'i
                # caller tarafından handle edilir (fetch_binary kullanın)
                text = None
            else:
                # HTML için
                response.encoding = response.apparent_encoding or "utf-8"
                text = response.text

            # Dogrulama duvari: DergiPark bot suphesinde HTTP 200 ile
            # /search/verification sayfasini dondurur. Sessizce "0 sonuc"
            # gibi gorunmesin diye acik hata olarak isaretle.
            if "/search/verification" in str(response.url):
                return FetchResult(
                    url=response.url,
                    status_code=response.status_code,
                    text=None,
                    fetched_at=fetched_at,
                    content_hash=content_hash,
                    elapsed_ms=elapsed_ms,
                    success=False,
                    error=(
                        "DergiPark dogrulama duvari: arama 'gercek kisi' "
                        "dogrulamasi istiyor. Anahtar kelime aramasi icin "
                        "dergipark/openalex_search.py kullanin."
                    ),
                    headers=dict(response.headers),
                )

            return FetchResult(
                url=response.url,
                status_code=response.status_code,
                text=text,
                fetched_at=fetched_at,
                content_hash=content_hash,
                elapsed_ms=elapsed_ms,
                success=True,
                headers=dict(response.headers),
            )

        except requests.exceptions.Timeout:
            return FetchResult(
                url=url,
                status_code=0,
                text=None,
                fetched_at=fetched_at,
                content_hash=None,
                elapsed_ms=int((time.monotonic() - start) * 1000),
                success=False,
                error="Timeout",
            )
        except requests.exceptions.RequestException as e:
            return FetchResult(
                url=url,
                status_code=0,
                text=None,
                fetched_at=fetched_at,
                content_hash=None,
                elapsed_ms=int((time.monotonic() - start) * 1000),
                success=False,
                error=f"RequestException: {type(e).__name__}: {e}",
            )

    def fetch_binary(
        self,
        url: str,
        output_path: str,
    ) -> FetchResult:
        """Binary içerik (PDF) indirir, dosyaya yazar."""
        from datetime import datetime, timezone
        from pathlib import Path

        blocked_reason = self._check_blocked(url)
        if blocked_reason:
            return FetchResult(
                url=url,
                status_code=0,
                text=None,
                fetched_at=datetime.now(timezone.utc).isoformat(),
                content_hash=None,
                elapsed_ms=0,
                success=False,
                error=f"Engelli yol: {blocked_reason}",
            )

        self._enforce_rate_limit()

        start = time.monotonic()
        fetched_at = datetime.now(timezone.utc).isoformat()

        try:
            response = self.session.get(
                url,
                timeout=self.timeout,
                stream=True,
                allow_redirects=True,
            )
            elapsed_ms = int((time.monotonic() - start) * 1000)

            if response.status_code != 200:
                return FetchResult(
                    url=response.url,
                    status_code=response.status_code,
                    text=None,
                    fetched_at=fetched_at,
                    content_hash=None,
                    elapsed_ms=elapsed_ms,
                    success=False,
                    error=f"HTTP {response.status_code}",
                )

            output_file = Path(output_path)
            output_file.parent.mkdir(parents=True, exist_ok=True)

            hasher = hashlib.sha256()
            with open(output_file, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        hasher.update(chunk)

            content_hash = hasher.hexdigest()

            return FetchResult(
                url=response.url,
                status_code=response.status_code,
                text=str(output_file),  # binary için path döner
                fetched_at=fetched_at,
                content_hash=content_hash,
                elapsed_ms=int((time.monotonic() - start) * 1000),
                success=True,
                headers=dict(response.headers),
            )

        except requests.exceptions.RequestException as e:
            return FetchResult(
                url=url,
                status_code=0,
                text=None,
                fetched_at=fetched_at,
                content_hash=None,
                elapsed_ms=int((time.monotonic() - start) * 1000),
                success=False,
                error=f"RequestException: {type(e).__name__}: {e}",
            )

    def close(self) -> None:
        self.session.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


# Modül seviyesinde paylaşılan istemci (opsiyonel kolaylık)
_default_client: Optional[RespectfulHttpClient] = None


def get_default_client() -> RespectfulHttpClient:
    """Varsayılan istemciyi döner (singleton)."""
    global _default_client
    if _default_client is None:
        _default_client = RespectfulHttpClient()
    return _default_client
