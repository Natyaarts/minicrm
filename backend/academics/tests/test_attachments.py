import io
import os

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from academics.models import AcademicTask, AcademicTaskAttachment
from academics.storage import ATTACHMENT_MAX_SIZE

from .base import TASKS_URL, AcademicTaskTestBase, task_url

PDF_BYTES = b'%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< >>\n%%EOF\n'


def pdf(name='notes.pdf', content=PDF_BYTES):
    return SimpleUploadedFile(name, content, content_type='application/pdf')


def png(name='photo.png'):
    buf = io.BytesIO()
    Image.new('RGB', (4, 4), (200, 10, 10)).save(buf, format='PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


class AttachmentTests(AcademicTaskTestBase):
    def setUp(self):
        super().setUp()
        self.task = self.make_task(self.teacher, self.coord)
        self.other = self.make_task(self.teacher2, self.coord2)

    def upload(self, user, task, *files):
        return self.api(user).post(task_url(task.pk, 'attachments/'), {'files': list(files)}, format='multipart')

    def test_assignee_uploads_and_file_is_private(self):
        res = self.upload(self.teacher, self.task, pdf())
        self.assertEqual(res.status_code, 201, res.content)
        att = AcademicTaskAttachment.objects.get()
        self.assertEqual(att.original_name, 'notes.pdf')
        self.assertEqual(att.uploaded_by, self.teacher)
        path = os.path.abspath(att.file.path)
        # stored under PRIVATE_MEDIA_ROOT, never under MEDIA_ROOT, with a random (non-guessable) path
        self.assertTrue(path.startswith(os.path.abspath(settings.PRIVATE_MEDIA_ROOT)))
        self.assertFalse(path.startswith(os.path.abspath(settings.MEDIA_ROOT)))
        self.assertNotIn('notes', att.file.name)
        self.assertTrue(att.file.name.startswith('academic_tasks/'))
        # no URL leaked in the API
        listing = self.api(self.teacher).get(task_url(self.task.pk, 'attachments/')).json()
        self.assertEqual(len(listing), 1)
        self.assertNotIn('file', listing[0])
        self.assertNotIn('url', listing[0])
        # and the public media route cannot serve it
        res = self.api(self.admin).get(f'/api/media/{att.file.name}')
        self.assertEqual(res.status_code, 404)

    def test_download_scoped(self):
        self.upload(self.teacher, self.task, pdf())
        att = AcademicTaskAttachment.objects.get()
        url = task_url(self.task.pk, f'attachments/{att.pk}/')
        for user in (self.teacher, self.coord, self.head, self.admin):
            res = self.api(user).get(url)
            self.assertEqual(res.status_code, 200, user.username)
            self.assertEqual(b''.join(res.streaming_content), PDF_BYTES)
            self.assertIn('attachment', res['Content-Disposition'])
            self.assertEqual(res['X-Content-Type-Options'], 'nosniff')
        for user in (self.mentor, self.teacher2, self.coord2):
            self.assertEqual(self.api(user).get(url).status_code, 404, user.username)
        for user in (self.sales, self.student):
            self.assertEqual(self.api(user).get(url).status_code, 403, user.username)
        # attachment id paired with a task id the caller CAN see, but the attachment belongs elsewhere
        self.upload(self.teacher2, self.other, pdf('other.pdf'))
        other_att = AcademicTaskAttachment.objects.get(task=self.other)
        res = self.api(self.teacher).get(task_url(self.task.pk, f'attachments/{other_att.pk}/'))
        self.assertEqual(res.status_code, 404)

    def test_upload_to_out_of_scope_task_is_404(self):
        self.assertEqual(self.upload(self.teacher, self.other, pdf()).status_code, 404)
        self.assertFalse(AcademicTaskAttachment.objects.exists())

    def test_type_validation(self):
        bad = [
            SimpleUploadedFile('evil.svg', b'<svg onload="alert(1)"></svg>', content_type='image/svg+xml'),
            SimpleUploadedFile('page.html', b'<html></html>', content_type='text/html'),
            SimpleUploadedFile('run.exe', b'MZ....', content_type='application/octet-stream'),
            SimpleUploadedFile('data.zip', b'PK\x03\x04', content_type='application/zip'),
            SimpleUploadedFile('fake.pdf', b'not a pdf at all', content_type='application/pdf'),
            SimpleUploadedFile('noext', b'%PDF-1.4', content_type='application/pdf'),
        ]
        for f in bad:
            with self.subTest(name=f.name):
                self.assertEqual(self.upload(self.teacher, self.task, f).status_code, 400)
        self.assertFalse(AcademicTaskAttachment.objects.exists())
        self.assertEqual(self.upload(self.teacher, self.task, png()).status_code, 201)

    def test_size_limit(self):
        big = PDF_BYTES + b'0' * (ATTACHMENT_MAX_SIZE + 1)
        self.assertEqual(self.upload(self.teacher, self.task, pdf('big.pdf', big)).status_code, 400)
        self.assertFalse(AcademicTaskAttachment.objects.exists())

    def test_delete_only_uploader_or_admin(self):
        self.upload(self.teacher, self.task, pdf())
        att = AcademicTaskAttachment.objects.get()
        path = att.file.path
        url = task_url(self.task.pk, f'attachments/{att.pk}/')
        self.assertEqual(self.api(self.coord).delete(url).status_code, 403)  # can see the task, not the uploader
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.api(self.teacher).delete(url).status_code, 204)
        self.assertFalse(AcademicTaskAttachment.objects.exists())
        self.assertFalse(os.path.exists(path))

        self.upload(self.coord, self.task, pdf())
        att = AcademicTaskAttachment.objects.get()
        self.assertEqual(self.api(self.admin).delete(task_url(self.task.pk, f'attachments/{att.pk}/')).status_code,
                         204)

    def test_create_with_attachments_copies_file_per_assignee(self):
        res = self.api(self.coord).post(TASKS_URL, {
            'title': 'Lesson plan', 'assigned_to': [self.teacher.pk, self.mentor.pk], 'files': [pdf()],
        }, format='multipart')
        self.assertEqual(res.status_code, 201, res.content)
        tasks = AcademicTask.objects.filter(title='Lesson plan')
        self.assertEqual(tasks.count(), 2)
        atts = AcademicTaskAttachment.objects.filter(task__in=tasks)
        self.assertEqual(atts.count(), 2)
        self.assertEqual(len({a.file.name for a in atts}), 2)  # separate copies

    def test_create_with_bad_attachment_creates_nothing(self):
        res = self.api(self.coord).post(TASKS_URL, {
            'title': 'x', 'assigned_to': [self.teacher.pk],
            'files': [SimpleUploadedFile('a.svg', b'<svg/>', content_type='image/svg+xml')],
        }, format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertFalse(AcademicTask.objects.filter(title='x').exists())
