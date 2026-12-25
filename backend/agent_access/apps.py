from django.apps import AppConfig


class AgentAccessConfig(AppConfig):
    name = "agent_access"
    verbose_name = "MCP 服务"

    def ready(self):
        from . import keys  # noqa: F401  ends keys when the account changes
