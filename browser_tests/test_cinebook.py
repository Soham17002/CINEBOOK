import datetime
import pytest
from playwright.sync_api import Error as PlaywrightError, sync_playwright

BASE_URL = "http://127.0.0.1:8000"


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True)
        except PlaywrightError as exc:
            pytest.skip(f"Playwright Chromium is not installed in this environment: {exc}")
        browser_page = browser.new_page()
        yield browser_page
        browser.close()


def submit_filters(page):
    page.locator("form").first.evaluate("form => form.requestSubmit()")
    page.wait_for_load_state("networkidle")


def test_homepage_opens(page):
    response = page.goto(BASE_URL)
    assert response is not None and response.status == 200
    assert page.locator("body").is_visible()


def test_movie_search(page):
    page.goto(BASE_URL)
    search_box = page.locator("#movie-search")
    search_box.fill("Interstellar")
    search_box.press("Enter")
    page.wait_for_load_state("networkidle")
    assert "q=Interstellar" in page.url
    assert "Interstellar" in page.locator("body").inner_text()


def test_genre_filter(page):
    page.goto(BASE_URL)
    dropdown = page.locator("select[name='genre']")
    if dropdown.locator("option").count() > 1:
        dropdown.select_option(index=1)
        submit_filters(page)
        assert "genre=" in page.url


def test_language_filter(page):
    page.goto(BASE_URL)
    dropdown = page.locator("select[name='language']")
    if dropdown.locator("option").count() > 1:
        dropdown.select_option(index=1)
        submit_filters(page)
        assert "language=" in page.url


def test_release_year_filter(page):
    page.goto(BASE_URL)
    dropdown = page.locator("select[name='release_year']")
    if dropdown.locator("option").count() > 1:
        dropdown.select_option(index=1)
        submit_filters(page)
        assert "release_year=" in page.url


def test_popularity_sorting(page):
    page.goto(BASE_URL)
    dropdown = page.locator("select[name='sort']")
    option = dropdown.locator("option").filter(has_text="Popular").first
    value = option.get_attribute("value")
    assert value
    dropdown.select_option(value)
    submit_filters(page)
    assert f"sort={value}" in page.url


def test_rating_sorting(page):
    page.goto(BASE_URL)
    page.locator("select[name='sort']").select_option("rating")
    submit_filters(page)
    assert "sort=rating" in page.url


def test_newest_sorting(page):
    page.goto(BASE_URL)
    page.locator("select[name='sort']").select_option("newest")
    submit_filters(page)
    assert "sort=newest" in page.url


def test_lowest_ticket_price_sorting(page):
    page.goto(BASE_URL)
    page.locator("select[name='sort']").select_option("price_low")
    submit_filters(page)
    assert "sort=price_low" in page.url


def test_highest_ticket_price_sorting(page):
    page.goto(BASE_URL)
    page.locator("select[name='sort']").select_option("price_high")
    submit_filters(page)
    assert "sort=price_high" in page.url


def test_city_filter(page):
    page.goto(BASE_URL)
    dropdown = page.locator("select[name='city']")
    if dropdown.locator("option").count() > 1:
        dropdown.select_option(index=1)
        submit_filters(page)
        assert "city=" in page.url


def test_theater_filter(page):
    page.goto(BASE_URL)
    dropdown = page.locator("select[name='theater']")
    if dropdown.locator("option").count() > 1:
        dropdown.select_option(index=1)
        submit_filters(page)
        assert "theater=" in page.url


def test_show_date_filter(page):
    page.goto(BASE_URL)
    date_input = page.locator("input[name='show_date']")
    date_input.fill(datetime.date.today().isoformat())
    submit_filters(page)
    assert "show_date=" in page.url


def test_show_time_filter(page):
    page.goto(BASE_URL)
    dropdown = page.locator("select[name='show_time']")
    if dropdown.locator("option").count() > 1:
        dropdown.select_option(index=1)
        submit_filters(page)
        assert "show_time=" in page.url


def test_pagination_next_preserves_query(page):
    page.goto(BASE_URL + "?sort=popularity")
    next_link = page.get_by_role("link", name="Next")
    if next_link.count():
        next_link.click()
        page.wait_for_load_state("networkidle")
        assert "page=2" in page.url
        assert "sort=popularity" in page.url


def test_movie_detail_page_and_recently_viewed(page):
    page.goto(BASE_URL)
    movie_link = page.locator("a.movie-button").first
    if movie_link.count():
        movie_link.click()
        page.wait_for_load_state("networkidle")
        assert "/movie/" in page.url
        page.goto(BASE_URL)
        assert "Recently Viewed" in page.locator("body").inner_text()


def test_recommendations_section_renders(page):
    page.goto(BASE_URL)
    assert "Recommended For You" in page.locator("body").inner_text()


def test_minimum_rating_filter(page):
    page.goto(BASE_URL)
    dropdown = page.locator("select[name='rating_min']")
    dropdown.select_option("8")
    submit_filters(page)
    assert "rating_min=8" in page.url


def test_exact_release_date_filter(page):
    page.goto(BASE_URL)
    date_input = page.locator("input[name='release_date']")
    date_input.fill("2009-01-01")
    submit_filters(page)
    assert "release_date=2009-01-01" in page.url


def test_movie_reviews_link_opens_reviews_section_not_admin(page):
    page.goto(BASE_URL)
    review_link = page.locator("a.movie-reviews-link").first
    if review_link.count():
        href = review_link.get_attribute("href")
        assert href is not None and "/admin/" not in href
        review_link.click()
        page.wait_for_load_state("networkidle")
        assert "/movie/" in page.url
        assert page.url.endswith("#reviews")
        assert page.locator("#reviews").is_visible()

