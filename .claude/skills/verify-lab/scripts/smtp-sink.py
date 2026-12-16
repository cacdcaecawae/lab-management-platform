"""A mailbox for the verify instance: takes every message on 127.0.0.1:2526, with no login and no encryption, and saves
it as backend/var/verify/mail/<n>.eml (cleanup.sh removes that folder). Not started by launch.sh: run it in a second
terminal while a feature that sends mail is driven, and stop it with Ctrl+C. In 系统管理 → 邮件 the server is 127.0.0.1,
the port 2526, the encryption 不加密, the account empty, the sender any address."""

import asyncio
import pathlib

PORT = 2526
OUT = pathlib.Path(__file__).resolve().parents[4] / "backend" / "var" / "verify" / "mail"


async def serve(reader, writer):
    async def say(line):
        writer.write(line.encode() + b"\r\n")
        await writer.drain()

    await say("220 verify-lab")
    while line := await reader.readline():
        verb = line[:4].upper()
        if verb == b"DATA":
            await say("354 go on")
            message = b""
            while (part := await reader.readline()) not in (b".\r\n", b""):
                message += part[1:] if part.startswith(b"..") else part  # dot-stuffed lines
            OUT.mkdir(parents=True, exist_ok=True)
            (OUT / f"{len(list(OUT.glob('*.eml'))) + 1:03d}.eml").write_bytes(message)
            await say("250 saved")
        elif verb == b"QUIT":
            await say("221 bye")
            break
        else:  # EHLO, MAIL FROM, RCPT TO, RSET, NOOP
            await say("250 ok")
    writer.close()


async def main():
    server = await asyncio.start_server(serve, "127.0.0.1", PORT)
    print(f"mail for the verify instance: 127.0.0.1:{PORT} -> {OUT}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
