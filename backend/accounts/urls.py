from django.urls import path

from . import password_reset, views

urlpatterns = [
    path("csrf/", views.CsrfView.as_view()),
    path("login/", views.LoginView.as_view()),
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
