import asyncio
import enum
import fcntl
import hashlib
import os
import shlex
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager, contextmanager, suppress
from dataclasses import asdict, dataclass
from dataclasses import field as dataclass_field
from pathlib import Path, PurePath
from typing import Any

from scarf._warnings import ignore_asyncssh_import_warnings
from scarf.result import Result
from scarf.split import QueueClosed, SplitQueue

with ignore_asyncssh_import_warnings():
    import asyncssh

BytesOrStr = bytes | str
KnownHosts = str | bytes | Sequence[str] | Path | None

type SCPPath = str | bytes | PurePath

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


class AuthenticationFailure(DeviceError):
    """SSH authentication failed for one or more targets."""

    def __init__(self, targets: str | Sequence[str]):
        normalized: tuple[str, ...]
        if isinstance(targets, str):
            normalized = (targets,)
        else:
            normalized = tuple(sorted(set(targets)))
        self.targets = normalized
        if len(normalized) == 1:
            message = f"SSH authentication failed for {normalized[0]}"
        else:
            message = "SSH authentication failed for " + ", ".join(normalized)
        super().__init__(message)


class SessionError(DeviceError):
    pass


class DeviceIdentityChanged(ConnectionError):
    """The SSH host key doesn't match the expected identity."""


class StreamError(DeviceError):
    pass


class RunError(DeviceError):
    pass


class CopyError(DeviceError):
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
    password: str = dataclass_field(repr=False)


class PasswordAttemptCache:
    """Cache the successful password index per target and password list."""

    def __init__(self) -> None:
        self._successful: dict[str, tuple[bytes, int]] = {}

    def preferred_index(self, target: str, passwords: tuple[str, ...]) -> int | None:
        cached = self._successful.get(target)
        if cached is None or cached[0] != _password_fingerprint(passwords):
            return None
        return cached[1]

    def remember(self, target: str, passwords: tuple[str, ...], index: int) -> None:
        self._successful[target] = (_password_fingerprint(passwords), index)

    def reset(self, target: str) -> None:
        self._successful.pop(target, None)


def _password_fingerprint(passwords: tuple[str, ...]) -> bytes:
    digest = hashlib.sha256()
    for password in passwords:
        encoded = password.encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return digest.digest()


class PasswordListHandler(AuthHandler):
    """Try configured passwords in order and cache the successful index."""

    def __init__(
        self,
        username: str,
        passwords: tuple[str, ...],
        target: str,
        cache: PasswordAttemptCache,
    ) -> None:
        self.username = username
        self.passwords = passwords
        self.target = target
        self.cache = cache

    def attempt_order(self) -> tuple[int, ...]:
        preferred = self.cache.preferred_index(self.target, self.passwords)
        if preferred is None:
            return tuple(range(len(self.passwords)))
        return (preferred, *(i for i in range(len(self.passwords)) if i != preferred))

    def remember_success(self, index: int) -> None:
        self.cache.remember(self.target, self.passwords, index)

    def reset_cache(self) -> None:
        self.cache.reset(self.target)


@dataclass
class PublicKeyHandler(AuthHandler):
    """Private key authentication handler."""

    username: str
    client_keys: list[str]
    passphrase: str | None = None


@dataclass(frozen=True)
class CopyProgress:
    src: SCPPath
    dest: SCPPath
    copied: int
    total: int


@dataclass(frozen=True)
class CopyFailure:
    error: Exception


type CopyEvent = CopyProgress | CopyFailure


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
        timeout: float = 10,
        *,
        identity: str | None = None,
        known_hosts: KnownHosts = (),
        verify_identity: bool = True,
        port: int = 22,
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
        self._port = port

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
        known_hosts = self._known_hosts
        client_factory = None
        host_key_client: HostKeyClient | None = None
        if known_hosts is not None and self._identity and self._verify_identity:
            # A discovered fingerprint is the trust source for scanner-created
            # devices. Do not let a separate known_hosts entry override it.
            known_hosts = _EMPTY_KNOWN_HOSTS
            host_key_client = HostKeyClient(self._identity)
            client_factory = lambda: host_key_client

        if isinstance(self._auth, PasswordListHandler):
            cached_index = self._auth.cache.preferred_index(
                self._auth.target, self._auth.passwords
            )
            last_auth_error: asyncssh.PermissionDenied | None = None
            for index in self._auth.attempt_order():
                try:
                    conn = await self._open_connection(
                        {
                            "username": self._auth.username,
                            "password": self._auth.passwords[index],
                            "preferred_auth": [AuthMethod.PASSWORD.value],
                        },
                        known_hosts,
                        client_factory,
                    )
                except asyncssh.PermissionDenied as exc:
                    if index == cached_index:
                        self._auth.reset_cache()
                        cached_index = None
                    last_auth_error = exc
                    continue

                await self._accept_connection(conn, host_key_client)
                self._auth.remember_success(index)
                return

            assert last_auth_error is not None
            self._auth.reset_cache()
            raise AuthenticationFailure(self._target) from last_auth_error

        auth_kwargs = self._auth.get_auth_kwargs() if self._auth is not None else {}
        try:
            conn = await self._open_connection(auth_kwargs, known_hosts, client_factory)
        except asyncssh.PermissionDenied as exc:
            raise AuthenticationFailure(self._target) from exc

        await self._accept_connection(conn, host_key_client)

    async def _open_connection(
        self,
        auth_kwargs: dict[str, Any],
        known_hosts: KnownHosts,
        client_factory: Any,
    ) -> asyncssh.SSHClientConnection:
        return await asyncio.wait_for(
            asyncssh.connect(
                self._target,
                port=self._port,
                known_hosts=known_hosts,
                client_factory=client_factory,
                **auth_kwargs,
            ),
            timeout=self._timeout,
        )

    async def _accept_connection(
        self,
        conn: asyncssh.SSHClientConnection,
        host_key_client: HostKeyClient | None,
    ) -> None:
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

    def _handle_auth(
        self, auth: AuthHandler | tuple[str, str] | None
    ) -> AuthHandler | None:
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

    async def copy_quiet(
        self,
        src: SCPPath | Sequence[SCPPath],
        dest: SCPPath,
        preserve: bool = False,
        recurse: bool = False,
        check_names: bool = True,
    ) -> tuple[CopyProgress | None, list[CopyFailure]]:
        progress: CopyProgress | None = None
        failures: list[CopyFailure] = []

        try:
            async for event in self.copy(
                src,
                dest,
                preserve=preserve,
                recurse=recurse,
                check_names=check_names,
            ):
                if isinstance(event, CopyProgress):
                    progress = event
                elif isinstance(event, CopyFailure):
                    failures.append(event)
        except CopyError as exc:
            failures.append(CopyFailure(exc))

        return progress, failures

    async def copy(
        self,
        src: SCPPath | Sequence[SCPPath],
        dest: SCPPath,
        preserve: bool = False,
        recurse: bool = False,
        check_names: bool = True,
    ) -> AsyncIterator[CopyEvent]:
        assert self._conn is not None, "not connected"

        events: SplitQueue[CopyEvent] = SplitQueue(maxsize=1)
        transfer_error: Exception | None = None

        def on_progress(src, dest, copied, total) -> None:
            events.put_nowait(CopyProgress(src, dest, copied, total), rank=1)

        def on_error(exc: Exception) -> None:
            events.put_nowait(CopyFailure(exc), rank=0)

        async def transfer() -> None:
            nonlocal transfer_error
            try:
                await asyncssh.scp(
                    src,
                    (self._conn, dest),
                    preserve=preserve,
                    recurse=recurse,
                    check_names=check_names,
                    progress_handler=on_progress,
                    error_handler=on_error,
                )
            except (OSError, asyncssh.Error) as exc:
                transfer_error = exc
            finally:
                events.close()

        transfer_task = asyncio.create_task(transfer())

        try:
            while True:
                try:
                    event = await events.get()
                except QueueClosed:
                    break
                yield event

            await transfer_task
            if transfer_error is not None:
                raise CopyError(transfer_error) from transfer_error
        finally:
            if not transfer_task.done():
                transfer_task.cancel()
            with suppress(asyncio.CancelledError):
                await transfer_task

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
            stderr = result.stderr
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8")
            raise RunError(
                f"Command returned non-zero status: {result.exit_status} {stderr}"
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
