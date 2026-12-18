"""Best-effort NDMA SACHET / IMD CAP RSS alert adapter with ETag & TTL caching."""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlparse

import httpx

from epihealth_probe.cache import TTLCache
from epihealth_probe.city_config import OfficialAlertsConfig
from epihealth_probe.models import OfficialAlertItem, OfficialAlertStatus

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _CachedFeedPayload:
    items: list[OfficialAlertItem]
    etag: str | None = None


class _SachetHtmlFeedParser(HTMLParser):
    """Parse NDMA SACHET server-rendered CAP RSS HTML (<dd><a>...</a></dd> + <span class='comments'>)."""

    def __init__(self) -> None:
        super().__init__()
        self.items: list[OfficialAlertItem] = []
        self._in_dd = False
        self._in_a = False
        self._in_comment = False
        self._cur_href: str | None = None
        self._cur_title_parts: list[str] = []
        self._cur_date_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "dd":
            self._in_dd = True
            self._cur_href = None
            self._cur_title_parts = []
        elif tag == "a" and self._in_dd:
            self._in_a = True
            self._cur_href = attr_map.get("href")
        elif tag == "span" and attr_map.get("class") == "comments":
            self._in_comment = True
            self._cur_date_parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_a:
            self._in_a = False
        elif tag == "dd" and self._in_dd:
            self._in_dd = False
            headline = " ".join("".join(self._cur_title_parts).split()).strip()
            if headline:
                identifier = None
                if self._cur_href:
                    qs = parse_qs(urlparse(self._cur_href).query)
                    ids = qs.get("identifier")
                    if ids:
                        identifier = ids[0]
                self.items.append(
                    OfficialAlertItem(
                        identifier=identifier,
                        headline=headline,
                        link=self._cur_href,
                    )
                )
        elif tag == "span" and self._in_comment:
            self._in_comment = False
            published = " ".join("".join(self._cur_date_parts).split()).strip()
            if published and self.items and self.items[-1].published_at is None:
                self.items[-1].published_at = published

    def handle_data(self, data: str) -> None:
        if self._in_a:
            self._cur_title_parts.append(data)
        elif self._in_comment:
            self._cur_date_parts.append(data)


def parse_cap_feed_items(raw_body: str) -> list[OfficialAlertItem]:
    """Parse either standard RSS 2.0 XML or SACHET XSLT-rendered HTML feed."""
    stripped = raw_body.lstrip()
    if stripped.startswith("<?xml") or "<rss" in stripped[:400].lower():
        try:
            root = ET.fromstring(raw_body)
            parsed: list[OfficialAlertItem] = []
            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                desc = (item.findtext("description") or "").strip()
                link = (item.findtext("link") or "").strip() or None
                pub_date = (item.findtext("pubDate") or "").strip() or None
                guid = (item.findtext("guid") or "").strip() or None
                headline = title or desc
                if headline:
                    parsed.append(
                        OfficialAlertItem(
                            identifier=guid,
                            headline=headline,
                            published_at=pub_date,
                            link=link,
                        )
                    )
            return parsed
        except ET.ParseError:
            pass

    parser = _SachetHtmlFeedParser()
    parser.feed(raw_body)
    return parser.items


def _filter_items_for_area(
    items: list[OfficialAlertItem],
    area_keywords: list[str],
) -> list[OfficialAlertItem]:
    if not area_keywords:
        return items
    matched: list[OfficialAlertItem] = []
    lowered_keywords = [kw.lower() for kw in area_keywords if kw.strip()]
    for item in items:
        haystack = item.headline.lower()
        for kw in lowered_keywords:
            if kw in haystack:
                matched.append(
                    item.model_copy(update={"matched_area": kw})
                )
                break
    return matched


class SachetAlertClient:
    """Best-effort client for NDMA SACHET CAP RSS / IMD CAP RSS alerts."""

    def __init__(
        self,
        *,
        http_client: httpx.Client | None = None,
        feed_cache: TTLCache[str, _CachedFeedPayload] | None = None,
    ) -> None:
        self._external_client = http_client
        self._feed_cache = feed_cache or TTLCache[str, _CachedFeedPayload](default_ttl_seconds=1200)
        self._last_etags: dict[str, str] = {}
        self._last_items: dict[str, list[OfficialAlertItem]] = {}

    def fetch_city_alerts(self, config: OfficialAlertsConfig) -> OfficialAlertStatus:
        """Fetch and filter active official CAP alerts, degrading gracefully on error."""
        feed_url = config.sachet_feed_url
        cached_entry = self._feed_cache.get_entry(feed_url)
        if cached_entry is not None:
            matched = _filter_items_for_area(cached_entry.value.items, config.area_keywords)
            return self._build_status(feed_url, matched, cached=True)

        headers: dict[str, str] = {"Accept": "application/rss+xml, application/xml, text/xml, text/html"}
        prior_etag = self._last_etags.get(feed_url)
        if prior_etag:
            headers["If-None-Match"] = prior_etag

        own_client = self._external_client is None
        client = self._external_client or httpx.Client(
            timeout=config.timeout_seconds, follow_redirects=True
        )
        try:
            resp = client.get(feed_url, headers=headers)
            if resp.status_code == 304 and prior_etag:
                items = self._last_items.get(feed_url, [])
                self._feed_cache.set(
                    feed_url,
                    _CachedFeedPayload(items=items, etag=prior_etag),
                    ttl_seconds=config.cache_ttl_seconds,
                )
                matched = _filter_items_for_area(items, config.area_keywords)
                return self._build_status(feed_url, matched, cached=True)

            resp.raise_for_status()
            etag = resp.headers.get("ETag")
            if etag:
                self._last_etags[feed_url] = etag
            items = parse_cap_feed_items(resp.text)

            # If primary feed is valid XML with 0 items and a fallback IMD feed is configured, check it.
            if not items and config.imd_rss_fallback_url and config.imd_rss_fallback_url != feed_url:
                try:
                    fb_resp = client.get(config.imd_rss_fallback_url, headers=headers)
                    if fb_resp.status_code == 200:
                        items = parse_cap_feed_items(fb_resp.text)
                except (httpx.HTTPError, ValueError):
                    pass

            self._last_items[feed_url] = items
            self._feed_cache.set(
                feed_url,
                _CachedFeedPayload(items=items, etag=etag),
                ttl_seconds=config.cache_ttl_seconds,
            )
            matched = _filter_items_for_area(items, config.area_keywords)
            return self._build_status(feed_url, matched, cached=False)
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Official SACHET alert feed unavailable (%s); using local HAP thresholds.", exc)
            return OfficialAlertStatus(
                source="NDMA SACHET / IMD CAP RSS",
                feed_url=feed_url,
                status="UNAVAILABLE",
                alerts=[],
                fallback_used=True,
                note=f"Official alert feed unreachable ({exc}); evaluated using local Ahmedabad HAP thresholds.",
                cached=False,
            )
        finally:
            if own_client:
                client.close()

    @staticmethod
    def _build_status(
        feed_url: str,
        matched: list[OfficialAlertItem],
        *,
        cached: bool,
    ) -> OfficialAlertStatus:
        if matched:
            return OfficialAlertStatus(
                source="NDMA SACHET / IMD CAP RSS",
                feed_url=feed_url,
                status="ACTIVE_ALERTS",
                alerts=matched,
                fallback_used=False,
                note=f"{len(matched)} matching regional CAP alert(s) found.",
                cached=cached,
            )
        return OfficialAlertStatus(
            source="NDMA SACHET / IMD CAP RSS",
            feed_url=feed_url,
            status="NONE_ACTIVE",
            alerts=[],
            fallback_used=False,
            note="No active IMD/SACHET alerts matching configured area keywords.",
            cached=cached,
        )
