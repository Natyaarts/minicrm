"""The Interakt client: documented request body (text only, no header), outcome classes, no key in errors."""
from unittest import mock

import requests

from call_reports.services import interakt

from .base import CEO, TOKEN, InteraktMock, ReportTestCase, fake_response

POST = 'call_reports.services.interakt.requests.post'
PARAMS = ['21 Dec 2026', '5:30 PM, 20 Dec', '5:30 PM, 21 Dec', '3 calls, Connected 1, Not picked 1, Missed 1',
          'Asha Bde: 3 calls, Connected 1, Not picked 1, Missed 1'] + ['-'] * 11


class InteraktClientTests(ReportTestCase):
    def test_request_matches_the_documented_body_without_header(self):
        fake = InteraktMock()
        with mock.patch(POST, side_effect=fake):
            message_id = interakt.send_template(self.cfg(), CEO, PARAMS, callback_data=42)
        self.assertEqual(message_id, 'msg-1')
        call = fake.calls[0]
        self.assertEqual(call['url'], 'https://api.interakt.ai/v1/public/message/')
        self.assertEqual(call['headers']['Authorization'], f'Basic {TOKEN}')   # the key as given, not re-encoded
        self.assertEqual(call['json'], {
            'countryCode': '+91', 'phoneNumber': '9800000001', 'type': 'Template', 'callbackData': '42',
            'template': {'name': 'daily_bde_call_report', 'languageCode': 'en', 'bodyValues': PARAMS},
        })
        self.assertNotIn('headerValues', call['json']['template'])
        self.assertEqual(len(call['json']['template']['bodyValues']), 16)

    def test_outcome_classes(self):
        cases = {'r400': False, 'r401': False, 'r429': False, 'noconnect': False,
                 'r500': True, 'timeout': True, 'connect_timeout': True, 'noid': True}
        for outcome, unknown in cases.items():
            with self.subTest(outcome=outcome), mock.patch(POST, side_effect=InteraktMock(sends=[outcome])):
                with self.assertRaises(interakt.InteraktError) as ctx:
                    interakt.send_template(self.cfg(), CEO, PARAMS, callback_data=1)
                self.assertEqual(isinstance(ctx.exception, interakt.InteraktOutcomeUnknown), unknown)
                self.assertEqual(ctx.exception.retryable, not unknown)

    def test_errors_never_contain_the_key(self):
        leaks = [
            requests.exceptions.ReadTimeout(f'Basic {TOKEN}'),
            fake_response(400, {'result': False, 'message': f'bad key {TOKEN}'}),
            fake_response(502, {'result': False, 'message': f'upstream error key={TOKEN}'}),
        ]
        for leak in leaks:
            effect = {'side_effect': leak} if isinstance(leak, Exception) else {'return_value': leak}
            with mock.patch(POST, **effect), self.assertRaises(interakt.InteraktError) as ctx:
                interakt.send_template(self.cfg(), CEO, PARAMS, callback_data=1)
            self.assertNotIn(TOKEN, ctx.exception.message)

    def test_body_values_cleaned_and_non_indian_refused(self):
        body = interakt.message_body(self.cfg(), CEO, ['a\nb', 'c\t\td', 'e     f'], 1)
        self.assertEqual(body['template']['bodyValues'], ['a b', 'c d', 'e f'])
        with self.assertRaises(interakt.InteraktRejected):
            interakt.message_body(self.cfg(), '+14155550100', PARAMS, 1)

    def test_missing_key_never_calls_interakt(self):
        with mock.patch(POST) as post, self.assertRaises(interakt.InteraktRejected):
            interakt.send_template(self.cfg(interakt_api_key=''), CEO, PARAMS, callback_data=1)
        post.assert_not_called()
