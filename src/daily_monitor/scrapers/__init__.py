from .generic import GenericScraper


def get_scraper(url: str) -> GenericScraper:
    return GenericScraper()
