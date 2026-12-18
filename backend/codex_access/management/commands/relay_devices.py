import asyncio

from django.core.management.base import BaseCommand

from codex_access.relay import server


class Command(BaseCommand):
    help = "Relay encrypted device messages behind the Phase HTTPS reverse proxy (one instance)."

    def add_arguments(self, parser):
        parser.add_argument("--host", default="0.0.0.0")
        parser.add_argument("--port", type=int, default=8091)

    def handle(self, *args, host, port, **options):
        async def run():
            async with server(host, port) as relay:
                await relay.wait_closed()

        asyncio.run(run())
