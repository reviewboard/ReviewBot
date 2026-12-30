"""Mixins for Review Bot API resources.

Version Added:
    5.0
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from djblets.webapi.errors import PERMISSION_DENIED

from reviewbotext.sessions import TaskSessionToken

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import TypeAlias

    from django.http import HttpRequest
    from djblets.webapi.resources.base import (
        WebAPIResource,
        WebAPIResourceHandlerResult,
    )

    _MixinBase: TypeAlias = WebAPIResource
else:
    _MixinBase: TypeAlias = object


class ReviewBotTaskResourceMixin(_MixinBase):
    """Mixin for all Review Bot task API resources.

    This provides authentication through task session tokens, allowing
    access to the API when initiated through a Review Bot tool task.

    Version Added:
        5.0
    """

    def call_method_view(
        self,
        request: HttpRequest,
        method: str,
        view: Callable[..., WebAPIResourceHandlerResult],
        *args,
        **kwargs,
    ) -> WebAPIResourceHandlerResult:
        """Call the API handler method.

        This will check for a task session token and ensure it's valid
        before calling the underlying API handler.

        Args:
            request (django.http.HttpRequest):
                The HTTP request from the client.

            method (str):
                The HTTP method used in the request.

            view (callable):
                The API handler function to call for the HTTP method.

            *args (tuple):
                Positional arguments to pass to the view.

            **kwargs (dict):
                Keyword arguments representing values captured from the URL.

        Returns:
            djblets.webapi.resources.base.WebAPIResourceHandlerResult:
            The resulting API result.
        """
        from reviewbotext.extension import ReviewBotExtension

        extension = ReviewBotExtension.instance

        if (not isinstance(extension, ReviewBotExtension) or
            not (user := extension.user)):
            # Review Bot isn't configured correctly. Block all access.
            return PERMISSION_DENIED

        token = TaskSessionToken.validate_request(
            request,
            local_site=request.local_site,
            user=user,
        )

        if not token:
            # No token was provided in the request, or the token wasn't valid.
            # In either case, deny permission from this resource.
            return PERMISSION_DENIED

        # The token was valid and the extension state is good. Pass
        # through to the API handler.
        request.user = user

        return super().call_method_view(
            request,
            method,
            view,
            *args,
            status_update=token.status_update,
            **kwargs,
        )
