"""Local browser form helper; excludes secrets and never submits bookings or payments."""

import ipaddress
import queue
import re
import threading
import tempfile
from concurrent.futures import Future
from urllib.parse import urlsplit


SAFE_FIELD_TYPES = {"text", "email", "tel", "url", "search", "number", "date", "month", "textarea", "select-one"}
SEARCH_BUTTON_NAME = re.compile(r"^\s*(?:search(?:\s+buses)?|find(?:\s+buses)?)\s*$", re.IGNORECASE)
BLOCKED_FIELD_HINTS = (
    "password",
    "passwd",
    "secret",
    "otp",
    "one-time",
    "verification",
    "auth code",
    "pin",
    "cvv",
    "cvc",
    "card",
    "credit",
    "debit",
    "bank",
    "routing",
    "account number",
    "social security",
    "ssn",
    "tax id",
)


def parse_browser_request(prompt: str) -> dict | None:
    """Parse an explicitly local browser request; never route its values to an LLM."""
    text = prompt.strip()
    site = re.search(
        r"(?P<url>https?://[^\s,;]+|(?:(?:www\.)?redbus(?:\.in)?|(?:[a-z0-9-]+\.)+[a-z]{2,})(?:/[^\s,;]*)?)",
        text,
        re.IGNORECASE,
    )
    if site and re.search(r"\bbus(?:es)?\b|\bbus\s+tickets?\b", text, re.IGNORECASE):
        prefix = text[: site.start()].strip()
        details = f"{prefix} {text[site.end():]}".strip()
        prefix = re.sub(
            r"\s+(?:on|at|using|via)\s*$", "", prefix, flags=re.IGNORECASE
        )
        explicit_origin = re.search(
            r"\b(?:boarding\s+point|boarding\s+stop)\s*(?:is|:)?\s*(.+?)(?=\s+(?:and\s+)?(?:destination|drop)\s+point\b|$)",
            details,
            re.IGNORECASE,
        )
        explicit_destination = re.search(
            r"\b(?:destination|drop)\s+point\s*(?:is|:)?\s*(.+?)\s*$",
            details,
            re.IGNORECASE,
        )
        route = re.search(r"\bfrom\s+(.+?)\s+to\s+(.+?)\s*$", prefix, re.IGNORECASE)
        if explicit_origin or explicit_destination or route:
            origin = (
                explicit_origin[1].strip(" .,!?:;")
                if explicit_origin
                else (route[1].strip(" .,!?:;") if route else "")
            )
            destination = (
                explicit_destination[1].strip(" .,!?:;")
                if explicit_destination
                else (route[2].strip(" .,!?:;") if route else "")
            )
            if re.search(r"\s+or\s+", destination, re.IGNORECASE):
                choices = [item.strip() for item in re.split(r"\s+or\s+", destination, flags=re.IGNORECASE)]
                raise ValueError(
                    "Choose one destination before searching: " + " or ".join(choices)
                )
            if origin and destination:
                url = site.group("url").rstrip(".,!?)").rstrip("/")
                if not url.startswith(("https://", "http://")):
                    url = f"https://{url}"
                host = urlsplit(url).netloc.casefold()
                if "redbus" in host and not host.endswith(".in"):
                    url = "https://www.redbus.in"
                return {
                    "kind": "search_form",
                    "url": url,
                    "fields": {"From": origin, "To": destination},
                }
    search = re.fullmatch(
        r"browser\s+search\s+(https://\S+)\s*\|\s*(.+)", text, re.IGNORECASE
    )
    if search:
        if "=" in search[2]:
            fields = _parse_field_pairs(search[2])
            return {"kind": "search_form", "url": search[1], "fields": fields}
        return {"kind": "search", "url": search[1], "query": search[2].strip()}
    fill = re.fullmatch(
        r"browser\s+fill\s+(https://\S+)\s*\|\s*(.+)", text, re.IGNORECASE
    )
    if fill:
        fields = _parse_field_pairs(fill[2])
        return {"kind": "fill", "url": fill[1], "fields": fields}
    return None


def looks_like_redbus_request(prompt: str) -> bool:
    """Detect RedBus requests that need a local browser action but lack enough route detail."""
    text = prompt.casefold()
    return "redbus" in text and bool(
        re.search(r"\bbus(?:es)?\b|\bsearch\b|\bfrom\b|\bto\b", text)
    )


def _parse_field_pairs(text: str) -> dict[str, str]:
    fields = {}
    for pair in text.split(";"):
        name, separator, value = pair.partition("=")
        name = name.strip()
        value = value.strip().strip("\"'")
        if not separator or not name or not value:
            raise ValueError("Use Field=value pairs separated by semicolons.")
        if any(secret in name.casefold() for secret in BLOCKED_FIELD_HINTS):
            raise ValueError("Do not include passwords, payment or verification fields in chat.")
        if name in fields:
            raise ValueError(f"Field '{name}' was specified more than once.")
        fields[name] = value
    return fields


def normalize_https_url(value: str) -> str:
    """Accept only an HTTPS website URL without embedded credentials."""
    value = value.strip()
    if not value:
        raise ValueError("Enter a website URL.")
    if "://" not in value:
        value = "https://" + value
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or any(char.isspace() for char in value)
    ):
        raise ValueError("Use a valid HTTPS URL. Do not include a username or password in the URL.")
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        address = None
    if address and not address.is_global:
        raise ValueError("Private or local IP addresses are not supported.")
    return value


def is_fillable_field(field: dict) -> bool:
    """Allow ordinary visible form values; exclude auth, payment and secret fields."""
    field_type = str(field.get("type", "")).casefold()
    hint = " ".join(
        str(field.get(key, ""))
        for key in ("label", "name", "placeholder", "autocomplete", "aria_label")
    ).casefold()
    return (
        field_type in SAFE_FIELD_TYPES
        and not field.get("disabled")
        and not field.get("readonly")
        and not any(blocked in hint for blocked in BLOCKED_FIELD_HINTS)
    )


def match_autocomplete_option(value: str, options: list[str]) -> int:
    """Return the unique exact/prefix match, or explain why a choice is needed."""
    def normalize(text):
        text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
        text = re.sub(r"\bboard\s+at\b", "", text, flags=re.IGNORECASE)
        return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))

    normalized = [normalize(option) for option in options]
    expected = normalize(value)
    matches = [index for index, option in enumerate(normalized) if option == expected]
    if not matches:
        matches = [
            index
            for index, option in enumerate(normalized)
            if option.startswith(expected)
        ]
    if not matches:
        matches = [
            index
            for index, option in enumerate(normalized)
            if expected in option
        ]
    if len(matches) == 1:
        return matches[0]
    if matches:
        suggestions = "; ".join(options[index] for index in matches[:8])
        raise ValueError(
            "Several locations match. Enter a more specific boarding point or city. "
            f"Suggestions: {suggestions}"
        )
    suggestions = "; ".join(options[:8])
    raise ValueError(
        "No matching location suggestion appeared. Enter a more specific location "
        "or choose it directly in the browser."
        + (f" Suggestions: {suggestions}" if suggestions else "")
    )


def autocomplete_query_variants(value: str) -> list[str]:
    """Try the requested text, then a city-level query without a stop-type suffix."""
    value = value.strip()
    variants = [value]
    city_query = re.sub(
        r"\s+(?:bus\s+(?:stand|station|stop)|boarding\s+point|drop\s+point)\s*$",
        "",
        value,
        flags=re.IGNORECASE,
    ).strip()
    if city_query and city_query.casefold() != value.casefold():
        variants.append(city_query)
    return variants


class LocalBrowserAssistant:
    """Temporary isolated Chromium session, intended for a local trusted user only."""

    def __init__(self):
        self._playwright = None
        self._context = None
        self._profile = None
        self._page = None
        self._origin = None
        self._commands = queue.Queue()
        self._worker = threading.Thread(
            target=self._run, name="chitti-local-browser", daemon=True
        )
        self._worker.start()

    def _run(self):
        while True:
            command, args, future = self._commands.get()
            if command == "shutdown":
                try:
                    self._close()
                    future.set_result(None)
                except Exception as exc:
                    future.set_exception(exc)
                return
            try:
                future.set_result(getattr(self, f"_{command}")(*args))
            except Exception as exc:
                future.set_exception(exc)

    def _call(self, command, *args):
        if not self._worker.is_alive():
            raise RuntimeError("The local browser helper is closed.")
        future = Future()
        self._commands.put((command, args, future))
        return future.result(timeout=45)

    @property
    def is_open(self):
        return self._call("has_page")

    @property
    def current_url(self):
        return self._call("page_url")

    @property
    def is_active(self):
        return self._call("has_session")

    def open(self, url: str) -> str:
        url = normalize_https_url(url)
        return self._call("open_page", url)

    def _open_page(self, url):
        self._close()
        from playwright.sync_api import sync_playwright

        self._profile = tempfile.TemporaryDirectory(prefix="chitti-browser-")
        try:
            self._playwright = sync_playwright().start()
            self._context = self._playwright.chromium.launch_persistent_context(
                user_data_dir=self._profile.name,
                headless=False,
                args=["--disable-sync", "--no-default-browser-check"],
            )
            self._page = (
                self._context.pages[0]
                if self._context.pages
                else self._context.new_page()
            )
            self._page.goto(url, wait_until="domcontentloaded", timeout=30000)
            self._origin = urlsplit(self._page.url).netloc.casefold()
            return self._page.url
        except Exception:
            self._close()
            raise

    def inspect_fields(self) -> list[dict]:
        return self._call("inspect_page_fields")

    def prepare_request(self, request: dict) -> dict:
        """Open the requested page, then map only explicit field labels without reading values."""
        url = normalize_https_url(request["url"])
        current = urlsplit(self.current_url) if self.is_open else None
        desired = urlsplit(url)
        if current and current.netloc.casefold() == desired.netloc.casefold():
            if self.current_url != url:
                self._call("navigate_same_site", url)
            opened = self.current_url
        else:
            opened = self.open(url)
        fields = self.inspect_fields()
        if request["kind"] == "search":
            eligible = [field for field in fields if is_fillable_field(field)]
            candidates = [
                field
                for field in eligible
                if field["type"] == "search"
                or "search" in " ".join(
                    str(field.get(key, ""))
                    for key in ("label", "name", "placeholder")
                ).casefold()
            ]
            if len(candidates) != 1:
                raise ValueError(
                    "Could not identify one unambiguous search box. Use Browser fill with explicit field labels instead."
                )
            return {
                "kind": "search",
                "url": opened,
                "query": request["query"],
                "fields": [
                    {
                        "index": candidates[0]["index"],
                        "label": self._field_label(candidates[0]),
                        "value": request["query"],
                    }
                ],
            }
        if request["kind"] not in {"fill", "search_form"}:
            raise ValueError("Unsupported local browser request.")
        eligible = [field for field in fields if is_fillable_field(field)]
        mapped = []
        for requested_label, value in request["fields"].items():
            needle = requested_label.casefold().strip()
            candidates = [
                field
                for field in eligible
                if needle
                in " ".join(
                    str(field.get(key, ""))
                    for key in ("label", "name", "placeholder", "aria_label")
                ).casefold()
            ]
            if len(candidates) != 1:
                raise ValueError(
                    f"Field '{requested_label}' was not found uniquely as a visible ordinary field."
                )
            mapped.append(
                {
                    "index": candidates[0]["index"],
                    "label": self._field_label(candidates[0]),
                    "value": value,
                }
            )
        return {"kind": request["kind"], "url": opened, "fields": mapped}

    @staticmethod
    def _field_label(field: dict) -> str:
        return str(
            field.get("label")
            or field.get("aria_label")
            or field.get("placeholder")
            or field.get("name")
            or f"Field {field['index'] + 1}"
        )

    def execute_request(self, request: dict) -> str:
        """Fill confirmed fields first, then click only a clearly labeled search control."""
        current = urlsplit(self.current_url)
        expected = urlsplit(request["url"])
        if current.scheme != "https" or current.netloc.casefold() != expected.netloc.casefold():
            raise RuntimeError("The browser page changed. Reopen and confirm the requested site.")
        values = {int(field["index"]): str(field["value"]) for field in request["fields"]}
        filled = self.fill_fields(values)
        if request["kind"] in {"search", "search_form"}:
            clicked = self._call("click_search_control")
            if not clicked:
                raise RuntimeError("The search box was filled, but no clearly labeled Search button was found. Review the page and search manually.")
            return f"Filled the search box and clicked the site's Search button. Review results on {self.current_url}."
        return f"Filled {filled} ordinary field(s) on {self.current_url}. Review and submit the site form yourself."

    def _inspect_page_fields(self):
        if not self._has_page():
            raise RuntimeError("Open a website in the local browser first.")
        self._page.locator("input, textarea, select, [role='combobox']").first.wait_for(
            state="visible", timeout=12000
        )
        return self._page.evaluate(
            """() => Array.from(document.querySelectorAll('input, textarea, select'))
              .filter(el => {
                const style = getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                return style.visibility !== 'hidden' && style.display !== 'none' &&
                  rect.width > 0 && rect.height > 0 && el.type !== 'hidden';
              })
              .map((el, index) => {
                el.setAttribute('data-chitti-field', String(index));
                                    const label = el.labels && el.labels.length
                  ? Array.from(el.labels).map(item => item.innerText.trim()).join(' ')
                                        : (el.getAttribute('aria-labelledby')
                                            ? el.getAttribute('aria-labelledby').split(/\\s+/).map(id => document.getElementById(id)?.innerText.trim() || '').join(' ')
                                            : '');
                return {
                  index,
                  type: el.tagName.toLowerCase() === 'textarea' ? 'textarea' :
                    (el.tagName.toLowerCase() === 'select' ? 'select-one' : (el.type || 'text')),
                  label,
                  name: el.name || '',
                  placeholder: el.getAttribute('placeholder') || '',
                  autocomplete: el.getAttribute('autocomplete') || '',
                  aria_label: el.getAttribute('aria-label') || '',
                  role: el.getAttribute('role') || '',
                  aria_autocomplete: el.getAttribute('aria-autocomplete') || '',
                  disabled: el.disabled,
                  readonly: el.readOnly || false,
                                    options: el.tagName.toLowerCase() === 'select'
                                        ? Array.from(el.options).filter(item => item.value).map(item => item.text.trim())
                                        : [],
                };
              })"""
        )

    def fill_fields(self, values: dict[int, str]) -> int:
        """Fill approved visible non-secret fields only; never click submit."""
        return self._call("fill_page_fields", values)

    def _fill_page_fields(self, values):
        if not self._has_page():
            raise RuntimeError("Open a website in the local browser first.")
        if urlsplit(self._page.url).netloc.casefold() != self._origin:
            raise RuntimeError(
                "The site changed domain. Confirm the new URL and reopen it before filling fields."
            )
        fields = {
            int(field["index"]): field for field in self._inspect_page_fields()
        }
        filled = 0
        for index, value in values.items():
            if not value:
                continue
            field = fields.get(int(index))
            if not field or not is_fillable_field(field):
                raise ValueError("A selected field is not eligible for safe filling.")
            locator = self._page.locator(f'[data-chitti-field="{int(index)}"]')
            if field["type"] == "select-one":
                locator.select_option(label=value)
            else:
                locator.fill(value)
                if field.get("aria_autocomplete") in {"list", "both"}:
                    self._select_autocomplete_value(
                        value,
                        field.get("label") or field.get("aria_label") or "location",
                        locator,
                    )
            filled += 1
        return filled

    def _click_search_control(self):
        if not self._has_page():
            raise RuntimeError("Open a website in the local browser first.")
        buttons = self._page.get_by_role("button", name=SEARCH_BUTTON_NAME)
        if buttons.count() != 1:
            return False
        button = buttons.first
        if not button.is_visible() or not button.is_enabled():
            return False
        button.click()
        try:
            self._page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            # SPA sites may update results without triggering a document navigation.
            pass
        return True

    def _select_autocomplete_value(self, value, field_label, locator):
        """Select one matching suggestion from ARIA options or RedBus's suggestion dialog buttons."""
        for variant in autocomplete_query_variants(value):
            if variant != value:
                locator.fill(variant)
            try:
                self._page.wait_for_timeout(900)
                dialog = self._page.get_by_role(
                    "dialog", name=re.compile("search suggestions", re.IGNORECASE)
                )
                if dialog.count() == 1:
                    controls = dialog.get_by_role("button").all()
                else:
                    controls = self._page.get_by_role("option").all()
                visible = [control for control in controls if control.is_visible()]
                labels = [control.inner_text().strip() for control in visible]
                nonempty = [
                    (control, label)
                    for control, label in zip(visible, labels)
                    if label
                ]
            except Exception:
                nonempty = []
            if not nonempty:
                continue
            labels = [label for _, label in nonempty]
            try:
                match = match_autocomplete_option(variant, labels)
            except ValueError as exc:
                if "Several locations match" in str(exc):
                    raise
                continue
            nonempty[match][0].click()
            return True
        tried = ", ".join(autocomplete_query_variants(value))
        raise ValueError(
            f"No matching location suggestion appeared for {field_label} when searching {tried}. "
            "Try choosing the closest city shown by RedBus."
        )

    def close(self):
        if self._worker.is_alive():
            self._call("close_page")

    def shutdown(self):
        if self._worker.is_alive():
            future = Future()
            self._commands.put(("shutdown", (), future))
            future.result(timeout=15)
            self._worker.join(timeout=2)

    def _has_page(self):
        return self._page is not None and not self._page.is_closed()

    def _has_session(self):
        return self._context is not None

    def _page_url(self):
        return self._page.url if self._has_page() else ""

    def _navigate_same_site(self, url):
        if not self._has_page():
            raise RuntimeError("Open a website in the local browser first.")
        if urlsplit(url).netloc.casefold() != urlsplit(self._page.url).netloc.casefold():
            raise RuntimeError("Navigation must remain on the currently open website.")
        self._page.goto(url, wait_until="domcontentloaded", timeout=30000)
        self._origin = urlsplit(self._page.url).netloc.casefold()
        return self._page.url

    def _close_page(self):
        self._close()

    def _close(self):
        if self._context:
            try:
                self._context.close()
            except Exception:
                pass
        if self._playwright:
            try:
                self._playwright.stop()
            except Exception:
                pass
        self._context = None
        self._playwright = None
        self._page = None
        self._origin = None
        if self._profile:
            self._profile.cleanup()
            self._profile = None
