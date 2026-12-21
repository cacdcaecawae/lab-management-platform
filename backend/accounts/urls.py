from django.urls import path

from . import devices, password_reset, security_email, sign_in, two_factor, views

urlpatterns = [
    path("csrf/", views.CsrfView.as_view()),
    path("login/", views.LoginView.as_view()),
    path("login/verify/", sign_in.VerifyLogin.as_view()),
    path("security/", devices.SecurityOverview.as_view()),
    path("security/email/", security_email.ChangeEmail.as_view()),
    path("security/two-factor/", two_factor.TwoFactor.as_view()),
    path("security/logout/", devices.RemoteLogout.as_view()),
    path("logout/", views.LogoutView.as_view()),
    path("me/", views.MeView.as_view()),
    path("member-options/", views.MemberOptions.as_view()),
    path("me/avatar/", views.AvatarView.as_view()),
    path("password/", views.PasswordChangeView.as_view()),
    path("password/forgot/", password_reset.ForgotPasswordView.as_view()),
    path("password/reset/", password_reset.ResetPasswordView.as_view()),
    path("register/", views.RegisterView.as_view()),
    path("register/email-code/", views.RegisterEmailCodeView.as_view()),
]
