"""
Generate the RSA key pair used to encrypt credentials (see users/login_crypto.py).

    python manage.py generate_login_keys --out /etc/minicrm/keys

Writes login_private.pem (mode 0600) and login_public.pem into --out, which must be outside the
repository. Then set LOGIN_RSA_PRIVATE_KEY_PATH=<out>/login_private.pem in the server's .env.
"""
import hashlib
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Generate an RSA key pair (3072-bit by default) for credential encryption, outside the repo.'

    def add_arguments(self, parser):
        parser.add_argument('--out', required=True, help='Directory to write the keys to (outside the repo).')
        parser.add_argument('--bits', type=int, default=3072, choices=[3072, 4096])
        parser.add_argument('--force', action='store_true', help='Overwrite existing key files.')

    def handle(self, *args, **options):
        out_dir = Path(options['out']).expanduser().resolve()
        repo_root = Path(settings.BASE_DIR).resolve().parent  # BASE_DIR is <repo>/backend
        if out_dir == repo_root or repo_root in out_dir.parents:
            raise CommandError(f'Refusing to write keys inside the repository ({repo_root}). Choose a directory outside it.')

        private_path = out_dir / 'login_private.pem'
        public_path = out_dir / 'login_public.pem'
        if not options['force'] and (private_path.exists() or public_path.exists()):
            raise CommandError(f'Key files already exist in {out_dir}. Use --force to replace them.')

        out_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

        private_key = rsa.generate_private_key(public_exponent=65537, key_size=options['bits'])
        private_pem = private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        public_key = private_key.public_key()
        public_pem = public_key.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        der = public_key.public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )

        self._write(private_path, private_pem, 0o600)
        self._write(public_path, public_pem, 0o644)

        kid = hashlib.sha256(der).hexdigest()[:16]
        self.stdout.write(self.style.SUCCESS(f"Wrote a {options['bits']}-bit key pair to {out_dir} (kid {kid})."))
        self.stdout.write(f'Set in the server .env:  LOGIN_RSA_PRIVATE_KEY_PATH={private_path}')
        self.stdout.write('Make the private key readable only by the user that runs the backend, then restart it.')

    @staticmethod
    def _write(path, data, mode):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        os.chmod(path, mode)  # also when the file already existed with other permissions
