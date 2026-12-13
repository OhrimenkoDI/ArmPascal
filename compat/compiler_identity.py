"""Bind APC build results to the selected FPC executable and compact RTL inputs."""
import hashlib
import json
import subprocess

from .rtl import sha


def compiler_version(compiler):
    try:
        version = subprocess.check_output([str(compiler), '-n', '-iV'], timeout=15, text=True).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f'TOOL001: Cannot query FPC version from {compiler}: {exc}') from exc
    if not version or len(version.splitlines()) != 1:
        raise ValueError(f'TOOL001: Invalid FPC version from {compiler}')
    return version


def identify(compiler, compact_rtl, arch, fpu):
    """Use the binary passed to the backend, never infer its identity from the cache."""
    actual = sha(compiler)
    result = {'compilerPath': str(compiler), 'compilerSha256': actual, 'rtlCompilerSha256': None}
    if compact_rtl is None:
        # The prebuilt full RTL has no compiler provenance manifest.
        return result
    marker = compact_rtl / 'rtl-result.json'
    try:
        report = json.loads(marker.read_bytes())
    except (OSError, ValueError) as exc:
        raise ValueError(f'TOOL002: Cannot read compact RTL metadata {marker}: {exc}') from exc
    inputs = report.get('inputs') if isinstance(report, dict) else None
    if not isinstance(inputs, dict) or report.get('status') != 'passed':
        raise ValueError(f'TOOL002: Invalid compact RTL metadata in {marker}')
    recorded = inputs.get('compilerSha256')
    if recorded != actual:
        raise ValueError(f'TOOL002: Compact RTL compiler SHA-256 {recorded} in {marker} '
                         f'does not match {compiler} ({actual})')
    if (inputs.get('architecture'), inputs.get('fpu')) != (arch, fpu):
        raise ValueError(f'TOOL002: Compact RTL in {marker} does not match {arch}/{fpu}')
    # Same canonical encoding as compat.rtl.ensure_compact_rtl.
    fingerprint = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    if fingerprint != report.get('fingerprint'):
        raise ValueError(f'TOOL002: Compact RTL inputs do not match the fingerprint in {marker}')
    result.update(rtlCompilerSha256=recorded, rtlFingerprint=fingerprint)
    return result
