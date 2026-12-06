"""SSH reverse-tunnel runner for Pinggy and localhost.run (no account, no token).

Started by entrypoint.py as a separate process, so it survives the server's in-place reloads
and a crash here never touches the server:

    python ssh_tunnel.py <pinggy|localhost-run> <target_host> <target_port> <url_file>

It connects to the provider with an ephemeral throw-away SSH key, asks it to forward a public
HTTPS hostname to ``target_host:target_port``, reads the public URL the provider prints and
writes it to ``url_file`` (read by app/tunnel.py). When the connection drops (Pinggy free
tunnels last about an hour) it reconnects with backoff; the URL then changes.

Only the standard library and asyncssh are used, so it needs no ssh binary in the image.
"""
import asyncio
import os
import re
import sys
import time
import warnings
from urllib.parse import urlparse

warnings.filterwarnings("ignore")  # cryptography's DSA deprecation notice, noise in the log

PROVIDERS = {
    "pinggy": {"host": "a.pinggy.io", "port": 443, "user": "tunnel", "listen_port": 0,
               "own_domains": ("pinggy.io",)},
    "localhost-run": {"host": "localhost.run", "port": 22, "user": "nokey", "listen_port": 80,
                      "own_domains": ("localhost.run",)},
}
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_URL = re.compile(r"https://[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9]")


def extract_url(text: str, provider: str) -> str | None:
    """First https URL in the provider's banner that is not one of its own site/admin links."""
    own = PROVIDERS[provider]["own_domains"]
    for url in _URL.findall(_ANSI.sub("", text)):
        host = urlparse(url).hostname or ""
        if not any(host == d or host.endswith("." + d) for d in own):
            return url
    return None


def _allow_shell_without_reply() -> None:
    """OpenSSH asks for the shell without requesting a reply, and localhost.run never answers
    one. asyncssh always waits for the reply, so send the request the OpenSSH way."""
    from asyncssh.channel import SSHClientChannel
    original = SSHClientChannel._make_request

    async def make_request(self, request, *args):
        if request == b"shell" and getattr(self, "_send_chan", None) is not None:
            self._send_request(request, *args)  # want_reply defaults to False
            return True
        return await original(self, request, *args)

    SSHClientChannel._make_request = make_request


def _write_url(path: str, url: str | None) -> None:
    if url is None:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(url + "\n")
    os.replace(tmp, path)


def _log(msg: str) -> None:
    print(f"[ssh-tunnel] {time.strftime('%H:%M:%S')} {msg}", flush=True)


async def run_once(provider: str, target_host: str, target_port: int, url_file: str) -> None:
    import asyncssh
    cfg = PROVIDERS[provider]
    _log(f"connecting to {cfg['host']}")
    conn = await asyncssh.connect(
        cfg["host"], cfg["port"], username=cfg["user"],
        client_keys=[asyncssh.generate_private_key("ssh-ed25519")],  # throw-away key, never stored
        known_hosts=None,  # the provider's keys are not pinned: see README, "Tunnel trust"
        agent_path=None, config=None, password=None, keepalive_interval=30, login_timeout=25)
    try:
        await conn.forward_remote_port("localhost", cfg["listen_port"], target_host, target_port)
        buf = []

        class Banner(asyncssh.SSHClientSession):
            def data_received(self, data, datatype):
                buf.append(data)

        session = asyncio.ensure_future(conn.create_session(
            Banner, request_pty=False, encoding="utf-8", errors="replace"))
        url = None
        for _ in range(60):
            await asyncio.sleep(0.5)
            url = extract_url("".join(buf), provider)
            if url or conn.is_closed():
                break
        if not url:
            raise RuntimeError("the provider did not report a public URL")
        _write_url(url_file, url)
        _log(f"public URL {url}")
        await conn.wait_closed()
        session.cancel()
        _log("connection closed by the provider")
    finally:
        _write_url(url_file, None)
        conn.close()


async def main(provider: str, target_host: str, target_port: int, url_file: str) -> None:
    _allow_shell_without_reply()
    delay = 5.0
    while True:
        started = time.monotonic()
        try:
            await run_once(provider, target_host, target_port, url_file)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _log(f"{type(exc).__name__}: {exc}")
        delay = 5.0 if time.monotonic() - started > 120 else min(delay * 2, 60.0)
        _log(f"reconnecting in {delay:.0f}s")
        await asyncio.sleep(delay)


if __name__ == "__main__":
    if len(sys.argv) != 5 or sys.argv[1] not in PROVIDERS:
        sys.exit(f"usage: ssh_tunnel.py <{'|'.join(PROVIDERS)}> <target_host> <target_port> <url_file>")
    try:
        asyncio.run(main(sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]))
    except KeyboardInterrupt:
        pass
