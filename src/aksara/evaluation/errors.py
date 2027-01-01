"""Typed errors for the offline evaluation harness."""


class EvaluationError(Exception):
    """Base error for evaluation runner failures."""


class DatasetValidationError(EvaluationError):
    """Raised when the golden dataset fails structural or checksum validation."""


class ChecksumMismatchError(DatasetValidationError):
    """Raised when a dataset artifact does not match its manifest checksum."""


class MissingArtifactError(DatasetValidationError):
    """Raised when a dataset artifact declared in the manifest is missing."""


class MissingEvaluationCaptureError(EvaluationError):
    """Raised when server-side retrieval capture is unavailable for a request."""


class ReplayObservationError(EvaluationError):
    """Raised when a replay observations file does not contain a required query."""


class ReportValidationError(EvaluationError):
    """Raised when an evaluation report file cannot be loaded or validated."""


class ThresholdConfigurationError(EvaluationError):
    """Raised when a thresholds configuration file is missing or invalid."""


class HttpQueryError(EvaluationError):
    """Raised when the question API does not return a successful contract response."""

    def __init__(self, status_code: int, error_code: str | None = None) -> None:
        self.status_code = status_code
        self.error_code = error_code
        suffix = f" ({error_code})" if error_code else ""
        super().__init__(f"question API returned HTTP {status_code}{suffix}")
