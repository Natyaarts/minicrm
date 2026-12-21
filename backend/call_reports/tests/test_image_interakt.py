"""PNG rendering, the private S3 image store and the Interakt client."""
import io
from unittest import mock

import requests
from PIL import Image

from call_reports.services import daily_calls, image_store, interakt, report_image
from telephony.models import SmartfloCall as SC

from .base import AWS_SECRET, CEO, DAY, SIGNATURE, TOKEN, FakeS3, InteraktMock, ReportTestCase, fake_response, ist

POST = 'call_reports.services.interakt.requests.post'
S3 = 'call_reports.services.image_store._client'
URL = (f'https://crm-private-reports.s3.ap-south-1.amazonaws.com/daily-call-reports/abc.png?X-Amz-Algorithm=AWS4'
       f'&X-Amz-Credential=AKIAFAKEKEYID%2F20261221&X-Amz-Signature={SIGNATURE}')
PARAMS = ['21 Dec 2026', '9:00 PM', '3', '1', '1', '1', '1h 02m']


class ImageTests(ReportTestCase):
    def report(self, **extra):
        r = daily_calls.build_report(DAY, ist(DAY, 21))
        r.update(extra)
        return r

    def test_png_is_valid_and_grows_with_rows_and_footers(self):
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 10), billsec=90)
        base = Image.open(io.BytesIO(report_image.render_png(self.report())))
        self.assertEqual((base.format, base.width), ('PNG', report_image.WIDTH))
        bigger = Image.open(io.BytesIO(report_image.render_png(self.report(
            admin_calls=2, yesterday_final={'date': '2026-12-20', 'total': 4, 'connected': 2,
                                            'not_picked_up': 1, 'missed': 1}))))
        self.assertGreater(bigger.height, base.height)

    def test_footer_lines(self):
        r = self.report(admin_calls=1, yesterday_final={'date': '2026-12-20', 'total': 4, 'connected': 2,
                                                        'not_picked_up': 1, 'missed': 1})
        texts = [t for _, t in report_image.footer_lines(r)]
        self.assertIn('+1 admin call (not included above)', texts)
        self.assertIn('Yesterday final: Total 4, Connected 2, Not picked up 1, Missed 1', texts)
        self.assertEqual(report_image.footer_lines(self.report()), [])

    def test_empty_report_long_names_and_builtin_font(self):
        self.bde.first_name = 'A very long salesperson name that will not fit in the column at all'
        self.bde.save()
        Image.open(io.BytesIO(report_image.render_png(self.report()))).verify()
        Image.open(io.BytesIO(report_image.render_png(self.report(rows=[])))).verify()
        with mock.patch.object(report_image, 'REGULAR_CANDIDATES', ()), \
                mock.patch.object(report_image, 'BOLD_CANDIDATES', ()):
            Image.open(io.BytesIO(report_image.render_png(self.report(admin_calls=1)))).verify()


class ImageStoreTests(ReportTestCase):
    def test_private_upload_random_name_and_24h_link(self):
        s3 = FakeS3()
        with mock.patch(S3, return_value=s3):
            key1, url = image_store.upload_png(self.cfg(), b'png')
            key2, _ = image_store.upload_png(self.cfg(), b'png')
        put = s3.puts[0]
        self.assertNotIn('ACL', put)                                   # never public; the bucket stays private
        self.assertEqual((put['ServerSideEncryption'], put['ContentType']), ('AES256', 'image/png'))
        self.assertRegex(key1, r'^daily-call-reports/[A-Za-z0-9_-]{32}\.png$')
        self.assertNotEqual(key1, key2)
        self.assertEqual(s3.presigned[0][0], 'get_object')
        self.assertEqual(s3.presigned[0][2], 86400)
        self.assertIn(key1 + '?', url)                                 # path ends in .png before the query string

    def test_client_uses_sigv4_and_the_dedicated_keys(self):
        with mock.patch('boto3.client') as client:
            image_store._client(self.cfg())
        kwargs = client.call_args.kwargs
        self.assertEqual((kwargs['region_name'], kwargs['aws_access_key_id']), ('ap-south-1', 'AKIAFAKEKEYID'))
        self.assertEqual(kwargs['config'].signature_version, 's3v4')

    def test_failure_is_redacted(self):
        with mock.patch(S3, return_value=FakeS3(fail=RuntimeError(f'bad key {AWS_SECRET}'))), \
                self.assertRaises(image_store.ImageStoreError) as ctx:
            image_store.upload_png(self.cfg(), b'png')
        self.assertNotIn(AWS_SECRET, str(ctx.exception))

    def test_redact_removes_signed_links(self):
        text = image_store.redact(f'failed to fetch {URL} with {TOKEN}', self.cfg())
        for secret in (SIGNATURE, TOKEN, 'X-Amz-Credential=AKIA'):
            self.assertNotIn(secret, text)
        self.assertIn('<signed image link removed>', text)


class InteraktClientTests(ReportTestCase):
    def test_request_matches_the_documented_body(self):
        fake = InteraktMock()
        with mock.patch(POST, side_effect=fake):
            message_id = interakt.send_template(self.cfg(), CEO, URL, PARAMS, callback_data=42)
        self.assertEqual(message_id, 'msg-1')
        call = fake.calls[0]
        self.assertEqual(call['url'], 'https://api.interakt.ai/v1/public/message/')
        self.assertEqual(call['headers']['Authorization'], f'Basic {TOKEN}')   # the key as given, not re-encoded
        self.assertEqual(call['json'], {
            'countryCode': '+91', 'phoneNumber': '9800000001', 'type': 'Template', 'callbackData': '42',
            'template': {'name': 'daily_sales_call_report', 'languageCode': 'en', 'headerValues': [URL],
                         'bodyValues': PARAMS},
        })

    def test_outcome_classes(self):
        cases = {'r400': False, 'r401': False, 'r429': False, 'noconnect': False,
                 'r500': True, 'timeout': True, 'connect_timeout': True, 'noid': True}
        for outcome, unknown in cases.items():
            with self.subTest(outcome=outcome), mock.patch(POST, side_effect=InteraktMock(sends=[outcome])):
                with self.assertRaises(interakt.InteraktError) as ctx:
                    interakt.send_template(self.cfg(), CEO, URL, PARAMS, callback_data=1)
                self.assertEqual(isinstance(ctx.exception, interakt.InteraktOutcomeUnknown), unknown)
                self.assertEqual(ctx.exception.retryable, not unknown)

    def test_errors_never_contain_the_key_or_the_signed_link(self):
        leaks = [
            requests.exceptions.ReadTimeout(f'Basic {TOKEN} {URL}'),
            fake_response(400, {'result': False, 'message': f'Media {URL} could not be fetched'}),
            fake_response(502, {'result': False, 'message': f'upstream error key={TOKEN}'}),
        ]
        for leak in leaks:
            effect = {'side_effect': leak} if isinstance(leak, Exception) else {'return_value': leak}
            with mock.patch(POST, **effect), self.assertRaises(interakt.InteraktError) as ctx:
                interakt.send_template(self.cfg(), CEO, URL, PARAMS, callback_data=1)
            self.assertNotIn(TOKEN, ctx.exception.message)
            self.assertNotIn(SIGNATURE, ctx.exception.message)

    def test_body_values_cleaned_and_non_indian_refused(self):
        body = interakt.message_body(self.cfg(), CEO, URL, ['a\nb', 'c\t\td', 'e     f'], 1)
        self.assertEqual(body['template']['bodyValues'], ['a b', 'c d', 'e f'])
        with self.assertRaises(interakt.InteraktRejected):
            interakt.message_body(self.cfg(), '+14155550100', URL, PARAMS, 1)

    def test_missing_key_never_calls_interakt(self):
        with mock.patch(POST) as post, self.assertRaises(interakt.InteraktRejected):
            interakt.send_template(self.cfg(interakt_api_key=''), CEO, URL, PARAMS, callback_data=1)
        post.assert_not_called()
