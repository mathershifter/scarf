import asyncio
import enum
import fcntl
import os
import shlex
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager, contextmanager, suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from scarf._warnings import ignore_asyncssh_import_warnings
from scarf.result import Result

with ignore_asyncssh_import_warnings():
    import asyncssh

BytesOrStr = bytes | str
KnownHosts = str | bytes | Sequence[str] | Path | None
# AsyncSSH treats an empty list as a request for its default known_hosts file.
_EMPTY_KNOWN_HOSTS = b"\n"

class HostKeyClient(asyncssh.SSHClient):
    """Capture a server key and optionally require a discovered fingerprint."""

    def __init__(self, expected_fingerprint: str | None = None):
        self.expected_fingerprint = expected_fingerprint
        self.fingerprint: str | None = None

    def validate_host_public_key(self, host, addr, port, key):
        self.fingerprint = key.get_fingerprint()
        return (
            self.expected_fingerprint is None
            or self.fingerprint == self.expected_fingerprint
        )


class DeviceError(Exception):
    pass


class SessionError(DeviceError):
    pass


class DeviceIdentityChanged(ConnectionError):
    """The SSH host key doesn't match the expected identity."""


class StreamError(DeviceError):
    pass


class RunError(DeviceError):
    pass


class AuthMethod(enum.StrEnum):
    PASSWORD = "password"
    PUBLICKEY = "publickey"
    KEYBOARDINTERACTIVE = "keyboard-interactive"
    HOSTBASED = "hostbased"
    GSSAPI_KEYEX = "gssapi-keyex"
    GSSAPI_WITH_MIC = "gssapi-with-mic"
    NONE = "none"

@dataclass
class AuthHandler:
    """Base class for authentication handlers."""

    def get_auth_kwargs(self) -> dict[str, Any]:
        return asdict(self)

@dataclass
class PasswordHandler(AuthHandler):
    """Password authentication handler."""
    username: str
    password: str

@dataclass
class PublicKeyHandler(AuthHandler):
    """Private key authentication handler."""

    username: str
    client_keys: list[str]
    passphrase: str | None = None


class DeviceLocked(Exception):
    pass


def lock_file(identifier: str, lock_dir: Path) -> Path:
    """Return the Path to the .lock file for this device identifier."""
    return Path(lock_dir) / f"{identifier}.lock"


@contextmanager
def device_lock(device: "Device", lock_dir: Path):
    """Exclusive per-device lock. Raises DeviceLocked if already held."""
    path = lock_file(device.target, lock_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as fd:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise DeviceLocked(
                f"Device {device.target} is locked — another command may be running"
            )
        try:
            fd.write(str(os.getpid()))
            fd.flush()
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)


class Device:
    """Async SSH device backed by asyncssh.

    Use the async context manager ``async with Device(...) as device:`` to
    ensure the connection is closed when done. When ``identity`` is omitted,
    the host key is checked against ``known_hosts``. Pass ``known_hosts=None``
    to disable that check, or pass an identity to pin a scanner-discovered key.
    """

    def __init__(
        self,
        target: str,
        auth: AuthHandler | tuple[str, str] | None = None,
        context: str | None = None,
        timeout: int = 10,
        *,
        identity: str | None = None,
        known_hosts: KnownHosts = (),
        verify_identity: bool = True,
    ):
        self._target = target
        self._auth = self._handle_auth(auth)
        self._timeout = timeout
        self._context: str | None = str(context) if context else None
        self._identity = identity
        self._known_hosts = (
            str(known_hosts) if isinstance(known_hosts, Path) else known_hosts
        )
        self._verify_identity = verify_identity

        # Populated by connect() / create()
        self._conn: asyncssh.SSHClientConnection | None = None
        self._prompt: str = ""
        # self._log = log.bind(target=target)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.close()

    async def connect(self) -> None:
        """Connect using known hosts, or verify a scanner-supplied identity."""
        auth_kwargs = self._auth.get_auth_kwargs() if self._auth is not None else {}
        known_hosts = self._known_hosts
        client_factory = None
        host_key_client: HostKeyClient | None = None
        if known_hosts is not None and self._identity and self._verify_identity:
            # A discovered fingerprint is the trust source for scanner-created
            # devices. Do not let a separate known_hosts entry override it.
            known_hosts = _EMPTY_KNOWN_HOSTS
            host_key_client = HostKeyClient(self._identity)
            client_factory = lambda: host_key_client
        conn = await asyncio.wait_for(
            asyncssh.connect(
                self._target,
                known_hosts=known_hosts,
                client_factory=client_factory,
                **auth_kwargs,
            ),
            timeout=self._timeout,
        )
        self._conn = conn
        try:
            if host_key_client and host_key_client.fingerprint != self._identity:
                raise DeviceIdentityChanged(
                    f"SSH identity at {self._target} does not match the expected fingerprint"
                )
        except BaseException:
            self._conn = None
            conn.close()
            with suppress(asyncssh.Error, OSError, TimeoutError):
                await conn.wait_closed()
            raise

        # self._log.info("connected")

    async def close(self) -> None:
        """Close the SSH connection."""
        conn, self._conn = self._conn, None
        if conn is not None:
            conn.close()
            with suppress(asyncssh.Error, OSError, TimeoutError):
                await conn.wait_closed()


    def _prefixed(self, cmd: str) -> str:
        """Prepend workspace cd so every command runs in the right directory.

        We cannot rely on asyncssh's ``cwd`` parameter (not always supported
        on network devices), so we prefix every command explicitly.
        """
        if not self._context:
            return cmd

        return f"cd {shlex.quote(self._context)} && {cmd}"


    def _handle_auth(self, auth: AuthHandler | tuple[str, str] | None) -> AuthHandler | None:
        if isinstance(auth, tuple):
            return PasswordHandler(username=auth[0], password=auth[1])
        return auth

    @asynccontextmanager
    async def context(self, context: str = ""):
        """Change the working directory for a block of commands."""
        _saved_context = self._context

        if context:
            self._context = context

        try:
            yield
        finally:
            self._context = _saved_context

    async def run(self, cmd: str) -> Result:
        """Run *cmd* and return its status, output, and device metadata."""
        assert self._conn is not None, "not connected"

        command = cmd
        cmd = self._prefixed(cmd)

        result = await self._conn.run(cmd)

        if isinstance(result.stdout, bytes):
            result.stdout = result.stdout.decode("utf-8")

        if isinstance(result.stderr, bytes):
            result.stderr = result.stderr.decode("utf-8")

        if result.exit_status is None:
            raise SessionError("Command failed, connection closed.")

        if result.stderr is None:
            result.stderr = ""

        if result.stdout is None:
            result.stdout = ""

        return Result(
            target=self.target,
            identity=self.identity,
            command=command,
            exit_status=result.exit_status,
            stdout=result.stdout,
            stderr=result.stderr,
        )

    async def stream(self, cmd: str) -> AsyncIterator[str]:
        """Run *cmd* and yield stdout lines as they arrive. Raises StreamError on non-zero exit."""
        assert self._conn is not None, "not connected"

        cmd = self._prefixed(cmd)

        async with self._conn.create_process(cmd) as process:
            async for line in process.stdout:
                if isinstance(line, bytes):
                    line = line.decode("utf-8")
                stripped = line.rstrip("\n")

                yield stripped

            complete = await process.wait()
            
            err = complete.stderr or ""
            if isinstance(err, bytes):
                err = err.decode("utf-8")

            if complete.exit_status != 0:
                raise StreamError(
                    f"Command failed, connection closed: {complete.exit_status} {err}"
                )

    async def send_command(self, cmd: str) -> BytesOrStr:
        """Run *cmd* in the workspace directory and return stdout."""
        result = await self.run(cmd)
        if result.exit_status != 0:
            raise RunError(
                f"Command returned non-zero status: {result.exit_status} {result.stderr}"
            )

        return result.stdout

    async def stream_command(self, cmd: str) -> AsyncIterator[str]:
        """Run *cmd* in the workspace directory and yield stdout lines.

        Convenience wrapper that applies the workspace prefix — symmetric with
        send_command(). Use stream() directly for commands that must not be
        workspace-prefixed.
        """
        async with self.context():
            async for line in self.stream(cmd):
                yield line

    @property
    def conn(self) -> asyncssh.SSHClientConnection:
        """Raw asyncssh connection, used by asyncssh.scp callers."""
        assert self._conn is not None, "not connected"
        return self._conn

    @property
    def target(self) -> str:
        return self._target

    @property
    def identity(self) -> str | None:
        """SSH server host-key fingerprint, when known."""
        return self._identity

    @property
    def prompt(self) -> str:
        return self._prompt
