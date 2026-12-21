import hashlib
from pathlib import Path

from django.contrib.auth import authenticate, logout, update_session_auth_hash
from django.core.cache import cache
from django.db import transaction
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.utils.decorators import method_decorator
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, NotFound, PermissionDenied, Throttled, ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from core import mail, modules
from core.exceptions import Conflict, MailFailed
from core.files import checked_upload, delete_name_on_commit, download
from core.notifications import notify

from . import captcha, devices, email_codes, sign_in
from .login_audit import record_attempt, record_throttle_minute, source_address
from .member_serializers import RegisterSerializer
from .models import ResearchGroup, User
from .serializers import EmailCodeSerializer, LoginSerializer, MeSerializer, MemberOptionSerializer, PasswordChangeSerializer

PENDING_LIMIT = 30  # per group: a leaked link cannot bury the managers in applications


class MemberOptions(ListAPIView):
    """Name selectors in enabled forms never need the member directory's contact details."""
    module_key = None
    serializer_class = MemberOptionSerializer

    def get_queryset(self):
        user = self.request.user
        enabled = self.request.modules
        if not (enabled & {"members", "projects", "meetings", "equipment", "specimens", "achievements"}
                or user.is_advisor and enabled & {"reports", "research"}
                or user.is_supervisor and "inventory" in enabled
                or (user.is_manager or user.is_approver) and "procurement" in enabled):
            raise PermissionDenied("此功能已关闭", code="module_disabled")
        rows = User.objects.filter(group_id=user.group_id, pending=False).only("id", "name").order_by("id")
        return rows.filter(is_active=True) if self.request.query_params.get("is_active") == "true" else rows


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(APIView):
    """Sets the csrftoken cookie. The SPA calls this once before the first POST."""

    permission_classes = [AllowAny]

    def get(self, request):
        return Response(status=status.HTTP_204_NO_CONTENT)


class LoginRateThrottle(SimpleRateThrottle):
    """Per account and address. Not per address alone: a whole lab may share one campus NAT address. Not per account
    alone: anyone could then keep someone locked out by failing on their (predictable) student number. The address is
    the one Nginx appends to X-Forwarded-For (REST_FRAMEWORK NUM_PROXIES). Counts live in the database cache, shared
    by every Gunicorn worker."""

    rate = "5/min"

    def get_ident(self, request):
        return source_address(request) or ""

    def get_cache_key(self, request, view):
        username = request.data.get("username", "") if isinstance(request.data, dict) else ""
        key = f"{str(username).strip().lower()}|{self.get_ident(request)}"
        return "throttle_login_" + hashlib.sha256(key.encode()).hexdigest()


# DRF only checks CSRF for already-authenticated sessions; protect login too (login CSRF).
@method_decorator(csrf_protect, name="dispatch")
class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    def throttled(self, request, wait):
        record_throttle_minute()
        super().throttled(request, wait)

    def post(self, request):
        data = LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        bucket = LoginRateThrottle().get_cache_key(request, self)
        if captcha.enabled() and captcha.required(bucket) and not captcha.verify(request, request.data.get("captcha")):
            return captcha.challenge("请完成人机验证后再登录")
        user = authenticate(request, **data.validated_data)
        if user is None:
            record_attempt(request, candidate=data.validated_data["username"])
            # Only someone who knows the password learns that the account is waiting.
            waiting = User.objects.filter(username=data.validated_data["username"], pending=True).first()
            if waiting and waiting.check_password(data.validated_data["password"]):
                raise PermissionDenied("账号正在等待管理员审核，通过后才能登录", code="pending_approval")
            if captcha.enabled() and captcha.failed(bucket):
                return captcha.challenge("用户名或密码错误，请完成人机验证后重试")
            raise AuthenticationFailed("用户名或密码错误", code="invalid_credentials")
        if captcha.enabled():
            cache.delete("challenge_" + bucket)
        return sign_in.begin(request, user)


class RegisterRateThrottle(SimpleRateThrottle):
    """Allow a campus sharing one address a full group of applicants plus a retry each. Failed forms count."""

    rate = "60/hour"

    def get_cache_key(self, request, view):
        return "throttle_register_" + hashlib.sha256((source_address(request) or "").encode()).hexdigest()


class EmailCodeRateThrottle(RegisterRateThrottle):
    """Counted apart from the applications: each applicant asks for a code once, again when the mail is slow."""

    def get_cache_key(self, request, view):
        return "throttle_email_code_" + hashlib.sha256((source_address(request) or "").encode()).hexdigest()


def registration_open():
    selected = modules.selection()
    return selected is None or "members" in selected


def registration_code(data):
    if not registration_open():
        raise PermissionDenied("自助注册已暂停，请稍后再试", code="module_disabled")
    return data.get("code") if isinstance(data, dict) else None


@method_decorator(csrf_protect, name="dispatch")
class RegisterEmailCodeView(APIView):
    """While mail is on, an application needs the code mailed to its address (RegisterView). Only with a group's link:
    without one nobody can make the site mail strangers."""

    permission_classes = [AllowAny]
    throttle_classes = [EmailCodeRateThrottle]

    def post(self, request):
        code = registration_code(request.data)
        group = ResearchGroup.objects.filter(signup_code=code).first() if isinstance(code, str) and code else None
        if group is None:
            raise ValidationError({"code": "注册链接已失效，请向课题组管理员要新的链接"})
        data = EmailCodeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if not mail.enabled():
            raise Conflict("本站没有开启邮件，注册不需要验证码", code="mail_off")
        email = data.validated_data["email"]
        left = email_codes.wait(email)
        if left:
            raise Throttled(detail=f"刚给这个邮箱发过验证码，请 {left} 秒后再试")
        mailed = email_codes.fresh()
        body = (
            f"你好，\n\n你正在 Phase 申请加入【{group.name}】，本次验证码：\n\n{mailed}\n\n"
            f"验证码 {email_codes.TTL // 60} 分钟内有效，请勿告诉他人。\n如果不是你本人操作，请忽略这封邮件。"
        )
        if not mail.send_quietly("[Phase] 注册验证码", body, [email], "注册验证码", highlight=mailed, heading="验证你的邮箱"):
            # Nothing arrived: the address may ask again at once, and a code it already has stays good.
            raise MailFailed("验证码邮件没有发出去，请稍后再试，或联系课题组管理员")
        email_codes.keep(email, mailed)
        return Response(status=status.HTTP_204_NO_CONTENT)


@method_decorator(csrf_protect, name="dispatch")
class RegisterView(APIView):
    """A student applies through their group's link: an inactive, pending account the group's managers approve. While
    mail is on, the application carries the code mailed to its address (RegisterEmailCodeView)."""

    permission_classes = [AllowAny]
    throttle_classes = [RegisterRateThrottle]

    def get_throttles(self):
        return super().get_throttles() if self.request.method == "POST" else []  # the page asking is no application

    def get(self, request):
        """What the registration page needs before its form: whether the address is checked with a mailed code."""
        if not registration_open():
            return Response({"verify_email": False, "open": False})
        return Response({"verify_email": mail.enabled()})

    def post(self, request):
        body = request.data if isinstance(request.data, dict) else {}
        code = registration_code(body)
        verify = mail.enabled()
        # Before the transaction: a wrong guess stays counted when the application is refused below. Only with the
        # group's link: without one nobody can use up the guesses of a code somebody else is waiting for.
        linked = isinstance(code, str) and code and ResearchGroup.objects.filter(signup_code=code).exists()
        code_ok = verify and linked and email_codes.matches(str(body.get("email", "")), body.get("email_code", ""))
        with transaction.atomic():
            # Locked by its code: closing or replacing the link waits for this application, or it no longer matches.
            # One application at a time per group, for the cap. Checked before the form, so without a valid link
            # nobody can probe which student numbers exist.
            group = ResearchGroup.objects.select_for_update().filter(signup_code=code).first() if isinstance(code, str) and code else None
            if group is None:
                raise ValidationError({"code": "注册链接已失效，请向课题组管理员要新的链接"})
            data = RegisterSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            if verify and not data.validated_data.get("email"):
                raise ValidationError({"email": ["请填写邮箱"]})
            if verify and not code_ok:
                raise ValidationError({"email_code": ["验证码不对或已过期，请重新获取"]})
            if User.objects.filter(group=group, pending=True).count() >= PENDING_LIMIT:
                raise Conflict("待审核的申请太多，请联系课题组管理员先处理", code="too_many_pending")
            user = data.save(group=group, email_verified_at=timezone.now() if verify else None)
            email_codes.forget(user.email)  # used
            notify(group.pk, f"{user.name} 申请加入课题组，请审核", "/members", role="manager")
        return Response(status=status.HTTP_201_CREATED)


class LogoutView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        if request.user.is_authenticated:
            request.user.web_devices.filter(session_id=request.session.session_key).exclude(
                trusted_until__gt=timezone.now()).delete()
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]  # allowed even before the initial password is changed

    def get(self, request):
        return Response(MeSerializer(request.user).data)

    @transaction.atomic
    def patch(self, request):
        user = User.objects.select_for_update().get(pk=request.user.pk)
        if user.must_change_password:
            raise PermissionDenied(detail="请先修改初始密码", code="password_change_required")
        data = MeSerializer(user, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
        return Response(data.data)


AVATAR_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
AVATAR_MAX_SIZE = 2 * 1024**2


class AvatarView(APIView):
    """The person's own picture. The page crops it to a 256px square JPEG before uploading, so no image library here;
    only picture extensions are kept and they are served as pictures (nosniff), never as a page."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.avatar:
            raise NotFound()
        response = download(request.user.avatar, Path(request.user.avatar.name).name)
        # avatar_url carries ?v=<uuid> which changes on every upload; cache privately to avoid refetching on every page.
        response["Cache-Control"] = "private, max-age=86400"
        return response

    def post(self, request):
        if request.user.must_change_password:
            raise PermissionDenied(detail="请先修改初始密码", code="password_change_required")
        uploaded, name = checked_upload(request, AVATAR_MAX_SIZE, AVATAR_TYPES)
        with transaction.atomic():
            # Locked: two uploads at once replace one another instead of orphaning a file.
            user = User.objects.select_for_update().get(pk=request.user.pk)
            storage, old_name = user.avatar.storage, user.avatar.name
            user.avatar.save(name, uploaded, save=False)
            try:
                with transaction.atomic():
                    user.save(update_fields=["avatar"])
                    if old_name:
                        delete_name_on_commit(storage, old_name)
            except Exception:
                storage.delete(user.avatar.name)
                raise
        return Response(MeSerializer(user).data)


class PasswordChangeView(APIView):
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        user = User.objects.select_for_update().get(pk=request.user.pk)
        if user.password != request.user.password:
            raise PermissionDenied("密码已变化，请重新登录")
        data = PasswordChangeSerializer(data=request.data, context={"request": request})
        data.is_valid(raise_exception=True)
        user.set_password(data.validated_data["new_password"])
        user.must_change_password = False
        user.save(update_fields=["password", "must_change_password"])
        update_session_auth_hash(request, user)
        devices.clear_others(user, request.session.session_key)
        devices.track_login(None, request, user)
        return Response(status=status.HTTP_204_NO_CONTENT)
