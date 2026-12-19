"""All outgoing mail goes through here. The SMTP account is set by the ops account in 系统管理 → 邮件 (SiteSettings);
while mail is off nothing is sent and alerts only show on the workbench. Callers write plain text; every message goes
out as that text and as the same text in the site's dress (html())."""

import logging
import os
import re
import smtplib
import socket
import ssl
from email.mime.image import MIMEImage
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

from django.core import mail as django_mail
from django.utils import timezone
from django.utils.html import escape

from .models import SiteSettings

logger = logging.getLogger(__name__)
TIMEOUT = 10  # seconds; a test mail waits this long at most for an unreachable server
SITE = "Phase"  # the sender's name in the mailbox, and the word beside the mark

# Tables and inline styles only: mail clients drop style sheets, and some of them every rule they do not know. QQ Mail
# dropped every style attribute holding the font shorthand with quoted family names (2026-12-17: the text lost its
# padding, the code its size), so: long-hand properties and unquoted names.
# Colours are the site's (frontend/src/styles/theme.css). The mark travels inside the message (cid:), so it shows
# where the site itself is not reachable from the mailbox.
FONT = "font-family:PingFang SC,Microsoft YaHei,Segoe UI,Helvetica,Arial,sans-serif;"
PAGE = f"""<!DOCTYPE html>
<html lang="zh-CN"><body style="margin:0;padding:0;background:#f2f3f5;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f2f3f5;"><tr><td align="center" style="padding:24px 12px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#ffffff;border:1px solid #e5e5ea;border-radius:12px;">
<tr><td style="padding:18px 28px;border-bottom:1px solid #e5e5ea;">
<img src="cid:phase-logo" width="28" height="28" alt="" style="vertical-align:middle;border:0;">
<span style="vertical-align:middle;padding-left:6px;{FONT}font-size:18px;line-height:28px;font-weight:600;color:#1d1d1f;">{SITE}</span>
</td></tr>
<tr><td style="padding:24px 28px;{FONT}font-size:15px;line-height:1.7;color:#1d1d1f;word-break:break-word;word-wrap:break-word;"><!--body--></td></tr>
<tr><td style="padding:14px 28px;border-top:1px solid #e5e5ea;{FONT}font-size:12px;line-height:1.6;color:#6e6e73;">此邮件由 {SITE} 自动发送。</td></tr>
</table>
</td></tr></table>
</body></html>"""
HEADING = f'<div style="padding-bottom:16px;{FONT}font-size:20px;line-height:28px;font-weight:600;color:#1d1d1f;">%s</div>'
CODE = (
    '<div style="margin:16px 0;padding:14px 0;background:#f2f3f5;border-radius:10px;text-align:center;'
    f'{FONT}font-size:30px;line-height:1.2;font-weight:600;letter-spacing:8px;color:#1d1d1f;">%s</div>'
)


BUTTON = (
    '<table role="presentation" cellpadding="0" cellspacing="0" style="margin-top:20px;"><tr>'
    '<td style="background:#0071e3;border-radius:8px;">'
    f'<a href="%s" style="display:inline-block;padding:9px 22px;{FONT}font-size:14px;line-height:20px;font-weight:600;color:#ffffff;'
    f'text-decoration:none;">打开 {SITE}</a></td></tr></table>'
)


def site_origin():
    """The site's own address for links in mail, from SITE_URL ("https://lab.example.edu.cn"; install.sh writes it).
    "" when it is not set; ValueError when it is not a bare HTTP(S) address, since a link built on it would lead
    somewhere else."""
    setting = os.environ.get("SITE_URL", "").strip()
    if not setting:
        return ""
    url = urlsplit(setting)
    if (
        url.scheme not in ("https", "http") or not url.hostname or url.username or url.password
        or url.port == 0  # reading it raises ValueError when the port is no number
        or "?" in setting or "#" in setting or url.path not in ("", "/")
        or chr(92) in setting or any(c.isspace() for c in setting)
    ):
        raise ValueError("SITE_URL 必须是站点 HTTP(S) 地址（不含账号、路径、查询或片段）")
    return setting.rstrip("/")


def _page_url(path):
    """Where a message's button leads: the page of the site at `path`, or "" (no path, no SITE_URL, or one that is no
    site address: the message then goes out without the button)."""
    try:
        origin = site_origin()
    except ValueError:
        return ""
    return f"{origin}{path}" if origin and path else ""


@cache
def _logo():
    return (Path(__file__).parent / "mail_logo.png").read_bytes()


def html(body, highlight="", url="", heading=""):
    """The message in the site's dress: the mark above, `body` as written (escaped, its line breaks and its runs of
    spaces kept, a name in 【】 set bold in the site's blue), a line of small print below. `highlight`: a code in the
    body the reader has to type in, set large on a line of its own. `url`: the page to act on, as a button under the
    text. `heading`: a title above the text."""
    text = escape(body).replace("  ", " &nbsp;").replace("\n", "<br>")
    text = re.sub(r"【[^【】<>]{1,60}】", r'<b style="color:#0071e3;">\g<0></b>', text)
    if highlight:
        text = text.replace(escape(highlight), CODE % escape(highlight), 1)
        text = re.sub(r"(?:<br>)*(<div[^>]*>[^<]*</div>)(?:<br>)*", r"\1", text)  # the block keeps its own distance
    if url:
        text += BUTTON % escape(url)
    if heading:
        text = HEADING % escape(heading) + text
    return PAGE.replace("<!--body-->", text)


def _config():
    # Read only: the row is created when the ops account opens 系统管理, so its history starts with the ops account,
    # not with whichever request first asked whether mail is on. No row yet means mail is off.
    return SiteSettings.objects.filter(pk=1).first()


def enabled():
    config = _config()
    return bool(config and config.mail_enabled)


def describe(exc):
    """The server's reason plus what to check, e.g. "535 Error: authentication failed。账号或授权码不对……"."""
    if isinstance(exc, smtplib.SMTPRecipientsRefused):  # one (code, reason) per refused address
        reason = "；".join(f"{to}: {code} {_text(text)}" for to, (code, text) in exc.recipients.items())
    elif isinstance(exc, smtplib.SMTPResponseException):
        reason = f"{exc.smtp_code} {_text(exc.smtp_error)}"
    else:
        reason = str(exc) or type(exc).__name__
    advice = hint(exc)
    return f"{reason[:400]}。{advice}" if advice else reason[:500]


def _text(value):
    return value.decode(errors="replace") if isinstance(value, bytes) else str(value)


def hint(exc):
    """What to check for the failures a school mailbox usually gives while it is being set up."""
    code = getattr(exc, "smtp_code", None)
    if isinstance(exc, smtplib.SMTPAuthenticationError) or code in (534, 535):
        return "账号或授权码不对。学校邮箱一般要先在网页邮箱的设置里开启 SMTP 服务、生成客户端授权码，这里填授权码，不是登录密码"
    if code == 530:  # e.g. "Must issue a STARTTLS command first", "Authentication required"
        return "服务器要求先加密或先登录。把加密方式改为 SSL 或 STARTTLS，并填写账号和授权码"
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "服务器不接受这个发件人。发件人地址一般必须和账号相同，可以把发件人留空"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "收件地址被拒。检查地址有没有写错；有的学校邮箱不允许发往校外"
    if isinstance(exc, smtplib.SMTPDataError):
        return "服务器拒收了这封邮件，常见原因是被判为垃圾邮件或超出发信频率。换一个收件地址再试，或者问学校网络中心"
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        if "AUTH" in str(exc):  # login() where the server offers no login, often only before encryption
            return "服务器在这里不提供登录，多数邮箱要先加密才允许登录。把加密方式改为 SSL 或 STARTTLS；服务器确实不需要登录时，把账号留空"
        return "这个端口不支持 STARTTLS。改用 SSL（一般是 465 端口）"
    if isinstance(exc, ssl.SSLCertVerificationError):
        if getattr(exc, "verify_code", None) in (62, 64):  # X509_V_ERR_HOSTNAME_MISMATCH, _IP_ADDRESS_MISMATCH
            return "证书上的域名和填写的服务器地址不一致。SMTP 服务器要填证书上的域名（例如 smtp.xxx.edu.cn），不要填 IP 地址或别名"
        return "服务器证书不受信任（自签名，或证书链不完整）。先确认填的是学校公布的 SMTP 地址；地址没错的话，要请学校网络中心处理"
    if isinstance(exc, (ssl.SSLError, smtplib.SMTPServerDisconnected)):
        return "加密方式和端口对不上。465 端口选 SSL，587 端口选 STARTTLS"
    if isinstance(exc, socket.gaierror):
        return "找不到这个服务器。检查 SMTP 服务器地址有没有拼错，以及这台机器能不能访问外网"
    if isinstance(exc, ConnectionRefusedError):
        return "服务器拒绝连接。检查端口"
    if isinstance(exc, TimeoutError):  # socket.timeout is TimeoutError
        return "连接超时。检查服务器地址、端口和加密方式（465 选 SSL）；云服务器通常封了 25 端口，改用 465"
    return ""


def send(subject, body, recipients, *, test=False, bcc=False, highlight="", link="", heading=""):
    """Send one message; False (nothing sent) while mail is off or there is no recipient. A test mail is sent even
    while mail is off, so the account can be tried before switching it on. SMTP errors are recorded as the last
    failure (shown in 系统管理) and raised. bcc: the recipients do not see each other's addresses. highlight, heading:
    see html(); the plain text starts with the heading too. link: the path of the page the reader acts on
    ("/purchases/reviews"); with SITE_URL set the message ends with its address, and shows it as a button."""
    config = _config()
    recipients = list(recipients)
    if not recipients or config is None or not (config.mail_enabled or test):
        return False
    password = config.mail_password
    try:
        if password is None or (config.mail_enabled and config.mail_username and not password):
            raise ValueError("无法读取邮件授权码，请核对原站点密钥或重新填写授权码")
        connection = django_mail.get_connection(
            host=config.mail_host,
            port=config.mail_port,
            username=config.mail_username,
            password=password,
            use_ssl=config.mail_security == SiteSettings.Security.SSL,
            use_tls=config.mail_security == SiteSettings.Security.STARTTLS,
            timeout=TIMEOUT,
        )
        url = _page_url(link)
        text = f"{heading}\n\n{body}" if heading else body
        message = django_mail.EmailMultiAlternatives(
            # Django encodes the address itself (a sender on a non-ASCII domain); SITE needs no quoting
            subject, f"{text}\n\n{url}" if url else text, f"{SITE} <{config.sender}>", [] if bcc else recipients,
            bcc=recipients if bcc else None, connection=connection,
        )
        message.attach_alternative(html(body, highlight, url, heading), "text/html")
        message.mixed_subtype = "related"  # the mark is part of the HTML, not a file attached to the message
        logo = MIMEImage(_logo(), "png")
        logo.add_header("Content-ID", "<phase-logo>")
        logo.add_header("Content-Disposition", "inline", filename="phase.png")
        message.attach(logo)
        sent = message.send()
    except Exception as exc:
        # update(), not save(): a failure is not a settings change and must not show in the settings history
        reason = describe(exc)
        echoed = password and (password in reason or password in str(exc))
        if echoed:
            reason = "邮件服务器返回了敏感信息，请检查邮件设置"
        SiteSettings.objects.filter(pk=config.pk).update(last_mail_error=reason, last_mail_error_at=timezone.now())
        if echoed:
            raise ValueError(reason) from None
        raise
    if sent and config.last_mail_error:
        SiteSettings.objects.filter(pk=config.pk).update(last_mail_error="", last_mail_error_at=None)
    return bool(sent)


def send_quietly(subject, body, recipients, what, *, bcc=False, highlight="", link="", heading=""):
    """For notifications after a commit: a failure is logged and recorded, never raised, so it cannot undo the
    change that triggered it."""
    try:
        return send(subject, body, recipients, bcc=bcc, highlight=highlight, link=link, heading=heading)
    except Exception:  # SMTP, DNS, timeouts: any of them must not turn a saved change into a 500
        logger.exception("%s邮件发送失败：%s", what, subject)
        return False
