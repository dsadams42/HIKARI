"""Optional OCRmyPDF/Tesseract adapter with no installation side effects."""

from __future__ import annotations

import shutil
import tempfile
from importlib import import_module
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
from pathlib import Path

from hikari.ocr.models import OcrAvailability, OcrPolicy, OcrRequest, OcrResult


OcrRunner = Callable[[Path, Path, tuple[str, ...], OcrPolicy], None]


class OcrMyPdfProvider:
    provider_id = "ocrmypdf"

    def __init__(
        self,
        *,
        runner: OcrRunner | None = None,
        executable_lookup: Callable[[str], str | None] = shutil.which,
        module_available: Callable[[str], bool] = lambda name: find_spec(name) is not None,
    ) -> None:
        self._runner = runner or self._run_ocrmypdf
        self._executable_lookup = executable_lookup
        self._module_available = module_available

    def availability(self) -> OcrAvailability:
        missing: list[str] = []
        if not self._module_available("ocrmypdf"):
            missing.append("ocrmypdf")
        if self._executable_lookup("tesseract") is None:
            missing.append("tesseract")
        try:
            provider_version = version("ocrmypdf")
        except PackageNotFoundError:
            provider_version = None
        return OcrAvailability(
            available=not missing,
            provider_id=self.provider_id,
            provider_version=provider_version,
            missing_dependencies=tuple(missing),
        )

    def process(self, request: OcrRequest, policy: OcrPolicy) -> OcrResult:
        availability = self.availability()
        if not availability.available:
            raise RuntimeError(
                "OCR provider is unavailable: " + ", ".join(availability.missing_dependencies)
            )
        if len(request.content) > policy.max_input_bytes:
            raise ValueError("OCR input exceeds byte limit")
        with tempfile.TemporaryDirectory(prefix="hikari-ocr-") as directory:
            source = Path(directory) / "source.pdf"
            destination = Path(directory) / "ocr.pdf"
            source.write_bytes(request.content)
            self._runner(source, destination, request.languages, policy)
            if not destination.is_file():
                raise RuntimeError("OCR provider did not produce an output PDF")
            content = destination.read_bytes()
        if len(content) > policy.max_output_bytes:
            raise ValueError("OCR output exceeds output byte limit")
        return OcrResult(
            source_artifact_id=request.source_artifact_id,
            content=content,
            provider_id=self.provider_id,
            provider_version=availability.provider_version or "injected",
            languages=request.languages,
        )

    @staticmethod
    def _run_ocrmypdf(
        source: Path,
        destination: Path,
        languages: tuple[str, ...],
        policy: OcrPolicy,
    ) -> None:
        ocrmypdf = import_module("ocrmypdf")

        ocrmypdf.ocr(
            source,
            destination,
            language=list(languages),
            skip_text=policy.skip_existing_text,
            optimize=0,
            progress_bar=False,
        )


__all__ = ["OcrMyPdfProvider"]
