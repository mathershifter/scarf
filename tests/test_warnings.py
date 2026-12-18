import warnings

from cryptography.utils import CryptographyDeprecationWarning

from scarf._warnings import ignore_asyncssh_import_warnings

DSA_WARNING = (
    "DSA is deprecated and support will be removed in a future release. "
    "Use a more modern signature algorithm."
)


def test_asyncssh_dsa_import_warning_is_filtered_narrowly():
    original_filters = warnings.filters.copy()

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with ignore_asyncssh_import_warnings():
            warnings.warn_explicit(
                DSA_WARNING,
                CryptographyDeprecationWarning,
                filename="asyncssh/crypto/dsa.py",
                lineno=1,
                module="asyncssh.crypto.dsa",
            )
            warnings.warn_explicit(
                DSA_WARNING,
                CryptographyDeprecationWarning,
                filename="other_crypto/dsa.py",
                lineno=2,
                module="other_crypto.dsa",
            )
            warnings.warn_explicit(
                "A different cryptography warning",
                CryptographyDeprecationWarning,
                filename="asyncssh/crypto/dsa.py",
                lineno=3,
                module="asyncssh.crypto.dsa",
            )
            warnings.warn("An unrelated warning", UserWarning)

    assert warnings.filters == original_filters
    assert [str(item.message) for item in caught] == [
        DSA_WARNING,
        "A different cryptography warning",
        "An unrelated warning",
    ]
    assert caught[0].filename == "other_crypto/dsa.py"
    assert caught[1].filename == "asyncssh/crypto/dsa.py"
    assert caught[2].category is UserWarning
