"""
The report PNG in a PRIVATE S3 bucket, for Interakt's image header.

- Key: CALL_REPORT_S3_PREFIX + 32 random URL-safe characters + '.png' (unguessable; nothing about the date,
  the people or the numbers in it). The '.png' ending is kept before the query string, for media fetchers that
  look at the extension.
- Uploaded with no ACL (the bucket's own private default applies; a bucket with ACLs disabled refuses ACL
  arguments anyway), server-side encryption and Content-Type image/png. Nothing is ever made public.
- Interakt gets a pre-signed GET link valid for CALL_REPORT_IMAGE_URL_HOURS (default 24). The link is a secret
  for its lifetime: it is never stored, printed or logged; errors are passed through redact().
- Old images: an S3 lifecycle rule on the prefix deletes them (see README); this code never deletes.

boto3 is imported here only, so --dry-run needs no AWS package configuration and no keys.
"""
import re
import secrets

KEY_RANDOM_BYTES = 24  # 32 URL-safe characters


class ImageStoreError(Exception):
    pass


_SIGNED_PARAMS = re.compile(r'(X-Amz-(?:Signature|Credential|Security-Token)=)[^&\s"\']+', re.IGNORECASE)
_URL = re.compile(r'https://[^\s"\']*X-Amz-[^\s"\']*', re.IGNORECASE)


def redact(text, cfg, extra=()):
    """Removes the Interakt key, AWS keys, any pre-signed S3 link and the given extra values from text."""
    text = str(text or '')
    for value in (*cfg.secrets, *extra):
        if value:
            text = text.replace(value, '***')
    text = _URL.sub('<signed image link removed>', text)
    text = _SIGNED_PARAMS.sub(r'\1***', text)
    return text[:1000]


def new_key(cfg):
    return f'{cfg.s3_prefix}{secrets.token_urlsafe(KEY_RANDOM_BYTES)}.png'


def _client(cfg):
    import boto3
    from botocore.config import Config

    kwargs = {'region_name': cfg.s3_region,
              'config': Config(signature_version='s3v4', s3={'addressing_style': 'virtual'},
                               retries={'max_attempts': 3, 'mode': 'standard'},
                               connect_timeout=10, read_timeout=30)}
    if cfg.aws_access_key_id and cfg.aws_secret_access_key:
        kwargs.update(aws_access_key_id=cfg.aws_access_key_id, aws_secret_access_key=cfg.aws_secret_access_key)
    return boto3.client('s3', **kwargs)


def upload_png(cfg, png_bytes):
    """(key, signed_url). Raises ImageStoreError with a redacted message."""
    if not cfg.s3_bucket:
        raise ImageStoreError('CALL_REPORT_S3_BUCKET is not set.')
    key = new_key(cfg)
    try:
        client = _client(cfg)
        client.put_object(Bucket=cfg.s3_bucket, Key=key, Body=png_bytes, ContentType='image/png',
                          ServerSideEncryption='AES256', CacheControl='private, max-age=86400')
        url = client.generate_presigned_url('get_object', Params={'Bucket': cfg.s3_bucket, 'Key': key},
                                            ExpiresIn=cfg.image_url_hours * 3600)
    except Exception as exc:  # botocore ClientError, NoCredentialsError, network errors
        raise ImageStoreError(f'S3 upload failed ({type(exc).__name__}): {redact(exc, cfg)}')
    return key, url
