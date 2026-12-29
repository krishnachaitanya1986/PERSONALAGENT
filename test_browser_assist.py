import unittest
from unittest.mock import PropertyMock, patch

from browser_assist import (
    LocalBrowserAssistant,
    SEARCH_BUTTON_NAME,
    autocomplete_query_variants,
    is_fillable_field,
    match_autocomplete_option,
    looks_like_redbus_request,
    normalize_https_url,
    parse_browser_request,
)


class BrowserAssistTests(unittest.TestCase):
    def test_normalizes_domain_to_https(self):
        self.assertEqual(normalize_https_url("example.com/book"), "https://example.com/book")

    def test_rejects_non_https_and_embedded_credentials(self):
        for value in (
            "http://example.com",
            "file:///etc/passwd",
            "https://user:password@example.com",
            "https://127.0.0.1/private",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_https_url(value)

    def test_allows_normal_fields_and_blocks_secrets(self):
        self.assertTrue(is_fillable_field({"type": "text", "label": "Full name"}))
        self.assertTrue(is_fillable_field({"type": "email", "label": "Email"}))
        self.assertFalse(is_fillable_field({"type": "password", "label": "Password"}))
        self.assertFalse(
            is_fillable_field({"type": "text", "name": "card_number"})
        )
        self.assertFalse(
            is_fillable_field({"type": "text", "label": "Verification code"})
        )
        self.assertFalse(
            is_fillable_field({"type": "text", "label": "Name", "readonly": True})
        )

    def test_browser_worker_lifecycle(self):
        assistant = LocalBrowserAssistant()
        self.assertFalse(assistant.is_open)
        self.assertFalse(assistant.is_active)
        assistant.close()
        assistant.shutdown()
        with self.assertRaises(RuntimeError):
            assistant.inspect_fields()

    def test_browser_chat_request_parsing(self):
        request = parse_browser_request(
            "Browser fill https://redbus.in | From=Delhi; To=Jaipur"
        )
        self.assertEqual(request["kind"], "fill")
        self.assertEqual(request["fields"], {"From": "Delhi", "To": "Jaipur"})
        request = parse_browser_request(
            "Browser search https://example.com | schedule lookup"
        )
        self.assertEqual(request["kind"], "search")
        self.assertEqual(request["query"], "schedule lookup")
        request = parse_browser_request(
            "Browser search https://redbus.in | From=Delhi; To=Jaipur"
        )
        self.assertEqual(request["kind"], "search_form")
        self.assertEqual(request["fields"], {"From": "Delhi", "To": "Jaipur"})
        natural = parse_browser_request(
            "Search buses from Delhi to Jaipur on redbus.in"
        )
        self.assertEqual(natural["kind"], "search_form")
        self.assertEqual(natural["url"], "https://redbus.in")
        self.assertEqual(natural["fields"], {"From": "Delhi", "To": "Jaipur"})
        for wording in (
            "Can you search for a bus from Delhi to Jaipur on redBus",
            "I need buses from Delhi to Jaipur at www.redbus.in",
            "Find me a bus from Delhi to Jaipur on https://www.redbus.in/",
        ):
            with self.subTest(wording=wording):
                parsed = parse_browser_request(wording)
                self.assertEqual(parsed["kind"], "search_form")
                self.assertEqual(parsed["fields"], {"From": "Delhi", "To": "Jaipur"})
        full_request = parse_browser_request(
            "Please search buses from Ganapavaram to Hyderabad on redbus.in, "
            "boarding point is Ganapavaram Bus Stand and destination point is Tarnaka"
        )
        self.assertEqual(
            full_request["fields"],
            {"From": "Ganapavaram Bus Stand", "To": "Tarnaka"},
        )
        self.assertTrue(
            looks_like_redbus_request(
                "Can you book/search a bus from Ganapavaram to Tarnaka on RedBus?"
            )
        )
        self.assertFalse(looks_like_redbus_request("Tell me about bus history"))
        with self.assertRaisesRegex(ValueError, "Choose one destination"):
            parse_browser_request(
                "Search buses from Ganapavaram to Hyderabad on redbus.in, "
                "boarding point is Ganapavaram Bus Stand and destination point is Tarnaka or Ameerpet"
            )
        self.assertIsNone(parse_browser_request("hello assistant"))

    def test_booking_fields_match_accessible_names_and_keep_search_action(self):
        assistant = LocalBrowserAssistant.__new__(LocalBrowserAssistant)
        fields = [
            {"index": 0, "type": "text", "label": "", "aria_label": "From"},
            {"index": 1, "type": "text", "label": "", "aria_label": "To"},
            {"index": 2, "type": "password", "label": "", "aria_label": "Password"},
        ]
        with (
            patch.object(LocalBrowserAssistant, "is_open", new_callable=PropertyMock, return_value=False),
            patch.object(LocalBrowserAssistant, "current_url", new_callable=PropertyMock, return_value=""),
            patch.object(LocalBrowserAssistant, "open", return_value="https://redbus.in/"),
            patch.object(LocalBrowserAssistant, "inspect_fields", return_value=fields),
        ):
            prepared = assistant.prepare_request(
                {
                    "kind": "search_form",
                    "url": "https://redbus.in",
                    "fields": {"From": "Delhi", "To": "Jaipur"},
                }
            )
        self.assertEqual(prepared["kind"], "search_form")
        self.assertEqual(
            [(field["label"], field["value"]) for field in prepared["fields"]],
            [("From", "Delhi"), ("To", "Jaipur")],
        )

    def test_search_button_matching_is_specific(self):
        self.assertTrue(SEARCH_BUTTON_NAME.fullmatch("Search buses"))
        self.assertTrue(SEARCH_BUTTON_NAME.fullmatch("Search"))
        self.assertFalse(SEARCH_BUTTON_NAME.fullmatch("Search for Today"))
        self.assertFalse(SEARCH_BUTTON_NAME.fullmatch("Book now"))

    def test_confirmed_search_fills_then_clicks_search(self):
        assistant = LocalBrowserAssistant.__new__(LocalBrowserAssistant)
        events = []

        def fill_fields(values):
            events.append(("fill", values))
            return len(values)

        def call(command):
            events.append(("click", command))
            return True

        with (
            patch.object(LocalBrowserAssistant, "current_url", new_callable=PropertyMock, return_value="https://www.redbus.in/"),
            patch.object(assistant, "fill_fields", side_effect=fill_fields),
            patch.object(assistant, "_call", side_effect=call),
        ):
            reply = assistant.execute_request(
                {
                    "kind": "search_form",
                    "url": "https://www.redbus.in",
                    "fields": [
                        {"index": 0, "value": "Ganapavaram"},
                        {"index": 1, "value": "Hyderabad"},
                    ],
                }
            )
        self.assertEqual(events[0][0], "fill")
        self.assertEqual(events[1], ("click", "click_search_control"))
        self.assertIn("clicked the site's Search button", reply)

    def test_search_reports_when_site_button_is_missing(self):
        assistant = LocalBrowserAssistant.__new__(LocalBrowserAssistant)
        with (
            patch.object(LocalBrowserAssistant, "current_url", new_callable=PropertyMock, return_value="https://www.redbus.in/"),
            patch.object(assistant, "fill_fields", return_value=2),
            patch.object(assistant, "_call", return_value=False),
            self.assertRaisesRegex(RuntimeError, "no clearly labeled Search button"),
        ):
            assistant.execute_request(
                {
                    "kind": "search_form",
                    "url": "https://www.redbus.in",
                    "fields": [{"index": 0, "value": "Ganapavaram"}],
                }
            )

    def test_autocomplete_requires_one_unambiguous_location(self):
        self.assertEqual(
            match_autocomplete_option("Jaipur", ["Jaipur", "Jodhpur"]), 0
        )
        self.assertEqual(
            match_autocomplete_option(
                "ISBT Kashmiri Gate Delhi",
                ["ISBT Kashmiri GateDelhiBoard at", "Anand ViharDelhiBoard at"],
            ),
            0,
        )
        with self.assertRaisesRegex(ValueError, "Several locations match"):
            match_autocomplete_option(
                "Delhi", ["ISBT Kashmiri Gate Delhi", "Anand Vihar Delhi"]
            )
        with self.assertRaisesRegex(ValueError, "Several locations match"):
            match_autocomplete_option(
                "Delhi",
                [
                    "ISBT Kashmiri GateDelhiBoard at",
                    "Anand ViharDelhiBoard at",
                ],
            )
        with self.assertRaisesRegex(ValueError, "No matching location"):
            match_autocomplete_option("Unknown", ["Jaipur", "Jodhpur"])
        self.assertEqual(
            autocomplete_query_variants("Ganapavaram Bus Stand"),
            ["Ganapavaram Bus Stand", "Ganapavaram"],
        )
        self.assertEqual(
            match_autocomplete_option(
                autocomplete_query_variants("Ganapavaram Bus Stand")[1],
                ["Ganapavaram", "Gannavaram", "Gangavaram"],
            ),
            0,
        )

    def test_browser_chat_does_not_accept_credentials(self):
        with self.assertRaises(ValueError):
            parse_browser_request(
                "Browser fill https://example.com | Password=not-a-real-password"
            )


if __name__ == "__main__":
    unittest.main()