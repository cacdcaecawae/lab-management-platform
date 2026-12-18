"""Every message goes out as the caller's plain text and as the same text in the site's dress (core.mail.html)."""

import pytest

from conftest import enable_mail
from core import mail
from core.models import SiteSettings

pytestmark = pytest.mark.django_db


def test_a_message_carries_its_text_and_the_same_text_in_the_sites_dress(mailoutbox):
    enable_mail()
    body = "验证码：482915\n\n<b>10</b> 分钟内有效  & 两个空格"
    assert mail.send("[Phase] 注册验证码", body, ["new@example.edu"], highlight="482915") is True
    [message] = mailoutbox
    assert message.body == body and message.from_email == "Phase <lab@example.edu>"  # the name the mailbox lists
    [(page, kind)] = message.alternatives
    assert kind == "text/html"
    # as written: escaped, the line break and the run of spaces kept; the code alone on its line, once
    assert "&lt;b&gt;10&lt;/b&gt; 分钟内有效 &nbsp;&amp; 两个空格" in page
    assert page.count("482915") == 1 and ">482915</div>&lt;b&gt;" in page
    assert "<script" not in page and "http" not in page  # nothing fetched from anywhere: the mark travels with the message
    # QQ Mail drops a style holding the font shorthand or quoted names: the text then loses its padding, the code its size
    assert "font:" not in page and "'" not in page
    # the mark the page shows (cid:) is in the message, as part of it and not as a file attached
    [logo] = message.attachments
    assert 'src="cid:phase-logo"' in page and logo["Content-ID"] == "<phase-logo>"
    assert logo.get_content_type() == "image/png" and logo.get_content_disposition() == "inline"
    assert message.message().get_content_type() == "multipart/related"


def test_a_message_ends_with_a_button_to_its_page_when_the_site_knows_its_address(mailoutbox, monkeypatch):
    enable_mail()
    monkeypatch.setenv("SITE_URL", "https://lab.example.test/")
    mail.send("[采购待初审] PR-2026-0012", "请处理", ["mgr@example.edu"], link="/purchases/reviews")
    mail.send("[Phase] 注册验证码", "验证码：482915", ["new@example.edu"], highlight="482915")  # nothing to open
    unusable_addresses = (
        "", "https://lab.example.test/path?key=x", "ftp://lab.example.test", "https://lab.example.test:abc",
        "https://lab.example.test?",
    )
    for unusable in unusable_addresses:  # unset, or no site address
        monkeypatch.setenv("SITE_URL", unusable)
        mail.send("[采购待初审] PR-2026-0012", "请处理", ["mgr@example.edu"], link="/purchases/reviews")
    linked, code, *plain = mailoutbox
    assert linked.body == "请处理\n\nhttps://lab.example.test/purchases/reviews"
    assert 'href="https://lab.example.test/purchases/reviews"' in linked.alternatives[0][0] and "打开 Phase</a>" in linked.alternatives[0][0]
    for message in (code, *plain):
        assert "<a " not in message.alternatives[0][0] and "http" not in message.body
    assert len(plain) == len(unusable_addresses) and plain[0].body == "请处理"


def test_a_message_without_a_code_is_dressed_the_same_way(mailoutbox):
    enable_mail()
    SiteSettings.objects.filter(pk=1).update(mail_from="lab@例子.cn")  # a sender on a non-ASCII domain still sends
    mail.send("[采购待初审] PR-2026-0012", "第一行\n\n第二行", ["mgr@example.edu"])
    page = mailoutbox[0].alternatives[0][0]
    assert "第一行<br><br>第二行" in page and "此邮件由 Phase 自动发送。" in page
    assert mailoutbox[0].message()["From"] == "Phase <lab@xn--fsqu00a.cn>"


def test_a_heading_tops_the_message_and_a_name_in_brackets_stands_out(mailoutbox):
    enable_mail()
    body = "你正在申请加入【超声<1>】，验证码：\n\n482915\n\n10 分钟内有效"
    mail.send("[Phase] 注册验证码", body, ["new@example.edu"], highlight="482915", heading="验证你的邮箱")
    [message] = mailoutbox
    assert message.body == f"验证你的邮箱\n\n{body}"  # the plain text starts with it too
    page = message.alternatives[0][0]
    assert ">验证你的邮箱</div>你正在" in page
    assert '<b style="color:#0071e3;">【超声&lt;1&gt;】</b>' in page  # still escaped
    assert "验证码：<div" in page and ">482915</div>10 分钟" in page  # the code's block, not blank lines, keeps the distance
