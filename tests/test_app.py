"""The app starts and shows the upload screen without errors."""
from streamlit.testing.v1 import AppTest


def test_app_starts():
    at = AppTest.from_file("../app.py", default_timeout=60).run()
    assert not at.exception
    assert [t.label for t in at.tabs][:2] == ["Redaction (PDF)", "Anonymiser (CSV)"]
