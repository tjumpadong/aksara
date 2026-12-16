"""Authentication seam for question endpoint user-context resolution."""

from collections.abc import Awaitable, Callable

from aksara.domain.models import UserContext


class AuthenticationError(Exception):
    """Raised when a bearer token is missing, malformed, invalid, or expired."""


class AuthorizationError(Exception):
    """Raised when an authenticated caller lacks permission for the operation."""


UserContextResolver = Callable[[str], Awaitable[UserContext]]
