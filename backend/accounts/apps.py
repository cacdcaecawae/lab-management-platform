from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "accounts"
    verbose_name = "成员与课题组"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in
        from .devices import track_login

        user_logged_in.connect(track_login)
