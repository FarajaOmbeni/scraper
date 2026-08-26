from __future__ import annotations

from jumia_scraper.config import get_settings

_settings = get_settings()

BOT_NAME = _settings.crawler_bot_name
SPIDER_MODULES = ["jumia_scraper.spiders"]
NEWSPIDER_MODULE = "jumia_scraper.spiders"

ROBOTSTXT_OBEY = True
COOKIES_ENABLED = False
TELNETCONSOLE_ENABLED = False
DOWNLOAD_TIMEOUT = _settings.crawler_download_timeout_seconds
DOWNLOAD_MAXSIZE = _settings.crawler_download_maxsize_bytes
CONCURRENT_REQUESTS_PER_DOMAIN = _settings.crawler_concurrent_requests_per_domain
DOWNLOAD_DELAY = _settings.download_delay_seconds
RANDOMIZE_DOWNLOAD_DELAY = True

AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_START_DELAY = DOWNLOAD_DELAY
AUTOTHROTTLE_MAX_DELAY = 60
AUTOTHROTTLE_TARGET_CONCURRENCY = 0.5

EXTENSIONS = {"jumia_scraper.health.CrawlHealthExtension": 500}

RETRY_ENABLED = True
RETRY_TIMES = 2
RETRY_HTTP_CODES = [408, 429, 500, 502, 503, 504]

USER_AGENT = (
    _settings.validated_user_agent()
    if _settings.crawler_contact.strip()
    else f"{_settings.crawler_bot_name}/0.1 (live-fetch-disabled)"
)

ITEM_PIPELINES = {"jumia_scraper.pipelines.PostgresObservationPipeline": 300}
LOG_LEVEL = "INFO"
