from django.apps import AppConfig


class AccountConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'account'

    def ready(self):
        from account.image_signals import connect_account_image_optimizer

        connect_account_image_optimizer()
        from account import access_signals  # noqa: F401


