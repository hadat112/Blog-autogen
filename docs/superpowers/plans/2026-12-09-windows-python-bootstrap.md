# Windows automatic Python installation

User authorizes completing and rebuilding the Windows private release. Preserve prepared DB, config and embedding index; no paid samples or test suites.

- Reuse existing Python 3.11. If unavailable, run a PowerShell 5.1 bootstrap from install_windows.bat, then continue the normal locked dependency installation.
- Bootstrap downloads pinned uv 0.13.13 Windows binaries directly from official GitHub release assets. Verify both archive and executable SHA-256 before execution; verify cached executables too. No remote PowerShell installer is executed, so inherited installer-directory overrides cannot redirect installation. Official docs: https://docs.astral.sh/uv/getting-started/installation/ and https://docs.astral.sh/uv/guides/install-python/ .
- Install uv/Python under LOCALAPPDATA/StoryAutogen without changing PATH, system Python or registry defaults. Verify selected Python is 3.11 and create .venv directly in PowerShell, avoiding Unicode path handoff through batch files.
- Include bootstrap script in Windows ZIP and update user instructions. Bump app/lock/frontend version to 1.1.14 so old ZIP is not mistaken for the auto-install build.
- Review statically on this Mac; compile Python and inspect release contents. Windows execution is unverified. No test suites, AI/embedding calls or live publication.


Static review complete: inherited installer-directory overrides were eliminated by using direct binary downloads, and both cached/downloaded uv.exe are checked against pinned architecture-specific hashes before execution. Final reviewer found no Important/Critical findings. No Windows execution or test-suite run is claimed. Private 1.1.14 release will retain the same prepared DB/config/checkpoints as 1.1.13.
