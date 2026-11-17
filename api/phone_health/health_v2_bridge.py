"""Private fixed HAL Health bridge over the established strict SSH host key."""
import base64
import os
from pathlib import Path
import selectors
import subprocess
import time

_LIMIT = 3 * 1024 * 1024
_SSH_HOST = "rick@192.168.0.13"
_WINDOWS = r"""
$ErrorActionPreference='Stop'
$base=Join-Path $env:ProgramData 'BiggyHealthV2'
if (!(Test-Path -LiteralPath $base -PathType Container)) { exit 3 }
$dir=Get-Item -LiteralPath $base
if (($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { exit 4 }
__REFRESH__
$file=Join-Path $base 'snapshot.dpapi'
if (!(Test-Path -LiteralPath $file -PathType Leaf)) { exit 3 }
$meta=Get-Item -LiteralPath $file
if (($meta.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0 -or $meta.Length -gt 3149824) { exit 4 }
Add-Type -AssemblyName System.Security
$stream=[IO.File]::Open($file,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete)
try {
  $reader=[IO.BinaryReader]::new($stream)
  $enc=$reader.ReadBytes(3149825)
  if ($enc.Length -gt 3149824) { exit 4 }
  $bytes=[Security.Cryptography.ProtectedData]::Unprotect($enc,$null,[Security.Cryptography.DataProtectionScope]::LocalMachine)
  if ($bytes.Length -gt 3145728) { exit 4 }
  [Console]::OpenStandardOutput().Write($bytes,0,$bytes.Length)
} finally { $stream.Dispose() }
"""
_TOUCH = r"""
$marker=Join-Path $base 'refresh.json'
if (Test-Path -LiteralPath $marker) {
  if (((Get-Item -LiteralPath $marker).Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { exit 4 }
  [IO.File]::SetLastWriteTimeUtc($marker,[DateTime]::UtcNow)
} else {
  $stream=[IO.File]::Open($marker,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write)
  $stream.Dispose()
}
"""


def fetch(*, trigger=False):
    from . import _decode
    key = Path.home() / ".ssh/id_ed25519"
    script = _WINDOWS.replace("__REFRESH__", _TOUCH if trigger else "")
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    cmd = ["/usr/bin/ssh", "-T", "-i", str(key), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
           "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=5", "-o", "ClearAllForwardings=yes",
           _SSH_HOST, "powershell.exe -NoProfile -NonInteractive -EncodedCommand " + encoded]
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        stop = time.monotonic()+12
        try:
            data = bytearray()
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    remaining = stop-time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise TimeoutError("private Health bridge")
                    chunk = os.read(proc.stdout.fileno(), min(65536, _LIMIT+1-len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data)>_LIMIT:
                        raise ValueError("private Health response bound")
            code = proc.wait(timeout=max(.01, stop-time.monotonic()))
            if code == 3:
                return None
            if code != 0:
                raise ValueError("private Health bridge refused")
            return _decode(bytes(data))
        finally:
            if proc.poll() is None:
                proc.kill()
