import pytest

from frontend.components.preview import report_is_empty

HEAD = (
    "<!DOCTYPE html><html><head><title>RoW Report</title>"
    "<style>h1 { color: red; }</style><script>var x = 1;</script></head>"
)


@pytest.mark.parametrize("body", [
    "<body></body>",
    "<body><h1>Right-of-Way Report</h1></body>",
    "<body>\n  <h1>Report</h1>\n  <h2>Violations</h2>\n  <div></div>\n</body>",
    "<body><h1>Report</h1><table><tr><th>Time</th></tr></table></body>",
])
def test_a_report_with_only_headings_is_empty(body):
    assert report_is_empty((HEAD + body + "</html>").encode())


@pytest.mark.parametrize("body", [
    "<body><h1>Report</h1><p>Excavator at 00:12</p></body>",
    "<body><h1>Report</h1><table><tr><td>00:12</td></tr></table></body>",
    "<body><h1>Report</h1><img src='data:image/png;base64,AA=='></body>",
    "<body><h1>Report</h1><ul><li></li></ul></body>",
])
def test_a_report_with_content_is_not_empty(body):
    assert not report_is_empty((HEAD + body + "</html>").encode())
