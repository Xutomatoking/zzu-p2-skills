"""Render the saved presentation with an installed office application."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import time
from zipfile import BadZipFile, ZipFile

from lxml import etree
from pptx import Presentation
from pptx.exc import PackageNotFoundError

from .pdfout import inspect_pdf


# PowerPoint COM uses a shared desktop process. Serialize this tool's opens and
# restore AutomationSecurity, without quitting an existing user session.
_POWERPOINT = r"""
$ErrorActionPreference = 'Stop'
$gate = New-Object System.Threading.Mutex($false, 'Local\SciCorePowerPointPdf')
$locked = $false
$ownedProcess = $null
$stage = 'lock'
try {
    try { $locked = $gate.WaitOne(60000) }
    catch [System.Threading.AbandonedMutexException] { $locked = $true }
    if (-not $locked) { throw 'PowerPoint export is busy.' }
    $stage = 'activate'
    $alreadyRunning = @(Get-Process -Name POWERPNT -ErrorAction SilentlyContinue).Count
    $app = New-Object -ComObject PowerPoint.Application
    try {
        if ($alreadyRunning -eq 0) {
            $started = @(Get-Process -Name POWERPNT -ErrorAction SilentlyContinue)
            if ($started.Count -eq 1) { $ownedProcess = $started[0] }
        }
        $previousSecurity = $app.AutomationSecurity
        $app.AutomationSecurity = 3
        $stage = 'open'
        $presentations = $app.Presentations
        try {
            $deck = $presentations.Open($env:SCI_PDF_INPUT, -1, 0, 0)
            $stage = 'save'
            try { $deck.SaveAs($env:SCI_PDF_OUTPUT, 32) }
            finally {
                try { $deck.Close() }
                finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($deck) }
            }
        }
        finally {
            [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($presentations)
        }
    } finally {
        try { if ($null -ne $previousSecurity) { $app.AutomationSecurity = $previousSecurity } }
        finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($app) }
    }
} catch {
    $cause = $_.Exception
    while ($cause.InnerException) { $cause = $cause.InnerException }
    [Console]::Error.WriteLine(('SCI_PDF_ERROR stage={0} hresult=0x{1:X8}' -f $stage,$cause.HResult))
    exit 1
} finally {
    if ($locked) {
        try {
            [GC]::Collect()
            [GC]::WaitForPendingFinalizers()
            if ($null -ne $ownedProcess) {
                # A new COM client can attach to an instance that is still
                # shutting down. Only wait; never quit or kill a user's app.
                try { [void]$ownedProcess.WaitForExit(2500) }
                catch [System.InvalidOperationException] { }
                catch [System.ComponentModel.Win32Exception] { }
                finally { $ownedProcess.Dispose() }
            }
        } finally { $gate.ReleaseMutex() }
    }
    $gate.Dispose()
}
"""


def _commands(source, folder):
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"PowerPoint.Application\CLSID"):
                shell = shutil.which("powershell.exe")
        except OSError:
            shell = None
        if shell:
            yield "Microsoft PowerPoint", [shell, "-NoLogo", "-NoProfile", "-NonInteractive",
                                          "-Command", _POWERPOINT]
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if not office and os.name == "nt":
        for root in ("ProgramFiles", "ProgramFiles(x86)"):
            binary = Path(os.environ.get(root, "")) / "LibreOffice/program/soffice.exe"
            if binary.is_file():
                office = str(binary)
                break
    if not office:
        mac_app = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
        office = str(mac_app) if mac_app.is_file() else None
    if office:
        yield "LibreOffice Impress", [office, "-env:UserInstallation="+(folder/"profile").as_uri(),
                                      "--headless", "--nologo", "--norestore", "--convert-to",
                                      "pdf:impress_pdf_Export", "--outdir", str(folder), str(source)]


def _can_retry_powerpoint(source, failure):
    hr = failure.get("hresult")
    # Unregistered server, missing/denied file, parameter, format, or disk errors.
    if hr in {"0x80040154", "0x80070002", "0x80070003", "0x80070005", "0x80070057",
              "0x80070070", "0x80030050", "0x800300FB", "0x80030201", "0x8007000B"}:
        return False
    if failure.get("stage") == "open" and hr not in {
            "0x80010001", "0x8001010A", "0x80010108", "0x800706BA", "0x80010007", "0x80004005"}:
        return False
    try:
        with ZipFile(source) as archive:
            if archive.testzip() or not {"[Content_Types].xml", "ppt/presentation.xml"} <= set(archive.namelist()):
                return False
        prs = Presentation(source)
        return len(prs.slides) > 0 and all(slide.slide_layout is not None for slide in prs.slides)
    except (OSError, BadZipFile, PackageNotFoundError, KeyError, ValueError, etree.XMLSyntaxError):
        return False


def _convert(engine, command, source, staged, failures):
    for attempt in (1, 2):
        staged.unlink(missing_ok=True)
        snapshot = None
        try:
            if engine == "Microsoft PowerPoint":
                # PowerPoint shares an out-of-process desktop instance. Give
                # every open a unique presentation name while keeping relative
                # links anchored in the directory of the delivered deck.
                with tempfile.NamedTemporaryFile(dir=source.parent, prefix="office-render-",
                                                 suffix=".pptx", delete=False) as copy:
                    snapshot = Path(copy.name)
                    with source.open("rb") as original:
                        shutil.copyfileobj(original, copy)
            subprocess.run(command, check=True, timeout=150, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                           cwd=source.parent if snapshot else None,
                           env=dict(os.environ, SCI_PDF_INPUT=str(snapshot or source), SCI_PDF_OUTPUT=str(staged)),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        except subprocess.CalledProcessError as error:
            failure = {"renderer": engine, "attempt": attempt, "error": "CalledProcessError",
                       "exit_code": error.returncode}
            marker = re.search(rb"SCI_PDF_ERROR stage=(\w+) hresult=(0x[0-9A-Fa-f]{8})",
                               error.stderr or b"")
            if marker:
                failure.update(stage=marker[1].decode(), hresult="0x"+marker[2][2:].decode().upper())
            failures.append(failure)
            if engine != "Microsoft PowerPoint" or attempt == 2 or not _can_retry_powerpoint(source, failure):
                return False
            open_e_fail = failure.get("stage") == "open" and failure.get("hresult") == "0x80004005"
            failure["retry_reason"] = "validated_pptx_open_e_fail" if open_e_fail else "office_transient_failure"
            time.sleep(2 if open_e_fail else .8)
        finally:
            if snapshot is not None:
                snapshot.unlink(missing_ok=True)


def render(source, destination, slide_count, size_pt):
    """Install a freshly validated PDF atomically, otherwise return fallback details."""
    source, destination = Path(source).resolve(), Path(destination).resolve()
    failures = []
    with tempfile.TemporaryDirectory(prefix=".office-pdf-", dir=destination.parent) as temporary:
        folder = Path(temporary)
        staged = folder / (source.stem+".pdf")
        for engine, command in _commands(source, folder):
            try:
                if not _convert(engine, command, source, staged, failures):
                    continue
                info = inspect_pdf(staged)
                if info["pages"] != slide_count or any(abs(a-b) > .5 for page in info["page_sizes_pt"]
                                                       for a,b in zip(page,size_pt)):
                    raise ValueError("PDF page count or size mismatch")
                # Files moved out of a private Windows temp directory retain its
                # ACL. Create the deliverable beside its destination first so it
                # inherits the same access as the PPTX and PNGs.
                with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".publish-",
                                                 suffix=".pdf", delete=False) as output:
                    publish = Path(output.name)
                try:
                    shutil.copyfile(staged, publish)
                    os.replace(publish, destination)
                finally:
                    publish.unlink(missing_ok=True)
                info["path"] = str(destination)
                return info, {"renderer":engine, "fidelity":"native", "source":"deck.pptx",
                              **({"attempts":failures} if failures else {})}
            except (subprocess.SubprocessError, RuntimeError, OSError, ValueError) as error:
                failures.append({"renderer":engine, "error":type(error).__name__})
    return None, {"renderer":"PyMuPDF", "fidelity":"limited_preview", "source":"deck.pptx",
                  "reason":"office_render_failed" if failures else "no_office_renderer",
                  "detail":"简化预览只能近似表示文字与矩形图片，母版、图形与字体以 PPTX 为准。",
                  "attempts":failures}
