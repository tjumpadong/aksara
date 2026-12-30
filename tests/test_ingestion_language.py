from aksara.domain.enums import DocumentLanguage
from aksara.ingestion.language import detect_language


def test_detects_thai_script_only() -> None:
    assert detect_language("นโยบายการลาออก") is DocumentLanguage.THAI


def test_detects_english_script_only() -> None:
    assert detect_language("Policy document 2026") is DocumentLanguage.ENGLISH


def test_detects_mixed_thai_and_english_script() -> None:
    assert detect_language("นโยบาย Policy") is DocumentLanguage.MIXED


def test_returns_declared_language_when_no_script_present() -> None:
    assert detect_language("1234 !!!", declared_language=DocumentLanguage.THAI) is (
        DocumentLanguage.THAI
    )


def test_returns_none_when_no_script_and_no_declared_language() -> None:
    assert detect_language("1234 !!!") is None
