"""Short, user facing description of a failed job search, for the Telegram alert."""
import requests


class SourceError(RuntimeError):
    """A source failure already described in a short sentence, ready for the alert."""


def describe_failure(filter_name: str, error: Exception) -> str:
    """One sentence for the alert when the search of a filter fails with an exception."""
    if isinstance(error, requests.RequestException):
        return f"{filter_name}: o site não respondeu."
    if isinstance(error, SourceError):
        return f"{filter_name}: {error}."
    return f"{filter_name}: erro ao ler as vagas ({error})."
