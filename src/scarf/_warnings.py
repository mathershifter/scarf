import warnings
from collections.abc import Generator
from contextlib import contextmanager

from cryptography.utils import CryptographyDeprecationWarning


@contextmanager
def ignore_asyncssh_import_warnings() -> Generator[None]:
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message=(
                r"^DSA is deprecated and support will be removed in a future "
                r"release\. Use a more modern signature algorithm\.$"
            ),
            category=CryptographyDeprecationWarning,
            module=r"^asyncssh\.crypto\.(?:misc|dsa)$",
        )
        yield
