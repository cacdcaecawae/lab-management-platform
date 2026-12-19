from base64 import urlsafe_b64encode

from cryptography.fernet import Fernet
from django.utils.crypto import salted_hmac


def site_cipher(namespace, purpose):
    key = salted_hmac(namespace, purpose, algorithm="sha256").digest()
    return Fernet(urlsafe_b64encode(key))


def smtp_cipher_v1():
    # Also used by the reversible SiteSettings migration.
    return site_cipher("phase.mail.v1", "smtp-password")
