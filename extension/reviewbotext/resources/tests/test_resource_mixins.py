"""Unit tests for reviewbotext.resources.mixins.

Version Added:
    5.0
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest import mock

import kgb
from django.contrib.auth.models import AnonymousUser
from djblets.webapi.errors import PERMISSION_DENIED
from reviewboard.webapi.resources import WebAPIResource

from reviewbotext.extension import ReviewBotExtension
from reviewbotext.resources.mixins import ReviewBotTaskResourceMixin
from reviewbotext.sessions import (
    TOKEN_HEADER,
    TaskSessionToken,
    ToolsRefreshToken,
)
from reviewbotext.tests.testcase import TestCase

if TYPE_CHECKING:
    from django.contrib.auth.models import User
    from django.http import HttpRequest
    from djblets.webapi.resources.base import WebAPIResourceHandlerResult
    from reviewboard.reviews.models import StatusUpdate
    from reviewboard.site.models import LocalSite


def _view(
    self,
    *args,
    **kwargs,
) -> WebAPIResourceHandlerResult:
    """A placeholder API handler.

    Args:
        *args (tuple, unused):
            Unused positional arguments.

        **kwargs (dict, unused):
            Unused keyword arguments.

    Returns:
        djblets.webapi.resources.base.WebAPIResourceHandlerResult:
        The result for the test.
    """
    return 200, {}


class _MyResource(ReviewBotTaskResourceMixin, WebAPIResource):
    """A test task resource.

    Version Added:
        5.0
    """


class ReviewBotTaskResourceMixinTests(kgb.SpyAgency, TestCase):
    """Unit tests for ReviewBotTaskResourceMixin.

    Version Added:
        5.0
    """

    fixtures = ['test_users']

    ######################
    # Instance variables #
    ######################

    #: The resource being tested.
    resource: _MyResource

    #: The Review Bot service user.
    user: User

    def setUp(self) -> None:
        """Set up state for the test."""
        super().setUp()

        self.resource = _MyResource()
        self.user = self.create_review_bot_user()

        self.spy_on(WebAPIResource.call_method_view,
                    owner=WebAPIResource)

    def test_call_method_view(self) -> None:
        """Testing ReviewBotTaskResourceMixin.call_method_view with a valid
        token
        """
        status_update = self._create_status_update()

        request = self._create_request(
            token=self._serialize_task_token(status_update),
        )

        result = self.resource.call_method_view(
            request=request,
            method='GET',
            view=_view,
            filediff_id='42',
        )

        self.assertEqual(result, (200, {}))
        self.assertEqual(request.user, self.user)
        self.assertSpyCalledOnceWith(
            WebAPIResource.call_method_view,
            request,
            'GET',
            _view,
            filediff_id='42',
            status_update=status_update,
        )

    def test_call_method_view_with_local_site(self) -> None:
        """Testing ReviewBotTaskResourceMixin.call_method_view with a token
        for a review request on the request's Local Site
        """
        local_site = self.create_local_site()
        status_update = self._create_status_update(local_site=local_site)

        request = self._create_request(
            token=self._serialize_task_token(status_update),
            local_site=local_site,
        )

        result = self.resource.call_method_view(
            request=request,
            method='GET',
            view=_view,
        )

        self.assertEqual(result, (200, {}))
        self.assertEqual(request.user, self.user)
        self.assertSpyCalledOnceWith(
            WebAPIResource.call_method_view,
            request,
            'GET',
            _view,
            status_update=status_update,
        )

    def test_call_method_view_with_local_site_token_without_local_site(
        self,
    ) -> None:
        """Testing ReviewBotTaskResourceMixin.call_method_view with a token
        for a Local Site review request on a global URL
        """
        local_site = self.create_local_site()
        status_update = self._create_status_update(local_site=local_site)

        request = self._create_request(
            token=self._serialize_task_token(status_update),
        )

        result = self.resource.call_method_view(
            request=request,
            method='GET',
            view=_view,
        )

        self.assertIs(result, PERMISSION_DENIED)
        self.assertSpyNotCalled(WebAPIResource.call_method_view)
        self.assertIsInstance(request.user, AnonymousUser)

    def test_call_method_view_with_global_token_on_local_site(self) -> None:
        """Testing ReviewBotTaskResourceMixin.call_method_view with a token
        for a global review request on a Local Site URL
        """
        local_site = self.create_local_site()
        status_update = self._create_status_update()

        request = self._create_request(
            token=self._serialize_task_token(status_update),
            local_site=local_site,
        )

        result = self.resource.call_method_view(
            request=request,
            method='GET',
            view=_view,
        )

        self.assertIs(result, PERMISSION_DENIED)
        self.assertSpyNotCalled(WebAPIResource.call_method_view)
        self.assertIsInstance(request.user, AnonymousUser)

    def test_call_method_view_with_other_local_site(self) -> None:
        """Testing ReviewBotTaskResourceMixin.call_method_view with a token
        for a review request on a different Local Site
        """
        local_site = self.create_local_site(name='site-1')
        other_local_site = self.create_local_site(name='site-2')
        status_update = self._create_status_update(local_site=local_site)

        request = self._create_request(
            token=self._serialize_task_token(status_update),
            local_site=other_local_site,
        )

        result = self.resource.call_method_view(
            request=request,
            method='GET',
            view=_view,
        )

        self.assertIs(result, PERMISSION_DENIED)
        self.assertSpyNotCalled(WebAPIResource.call_method_view)
        self.assertIsInstance(request.user, AnonymousUser)

    def test_call_method_view_with_tools_refresh_token(self) -> None:
        """Testing ReviewBotTaskResourceMixin.call_method_view with a tools
        refresh token
        """
        token = ToolsRefreshToken().serialize()
        assert token is not None

        request = self._create_request(token=token)

        result = self.resource.call_method_view(
            request=request,
            method='GET',
            view=_view,
        )

        self.assertIs(result, PERMISSION_DENIED)
        self.assertSpyNotCalled(WebAPIResource.call_method_view)
        self.assertIsInstance(request.user, AnonymousUser)

    def test_call_method_view_without_token(self) -> None:
        """Testing ReviewBotTaskResourceMixin.call_method_view without a
        token
        """
        request = self._create_request()

        result = self.resource.call_method_view(
            request=request,
            method='GET',
            view=_view,
        )

        self.assertIs(result, PERMISSION_DENIED)
        self.assertSpyNotCalled(WebAPIResource.call_method_view)
        self.assertIsInstance(request.user, AnonymousUser)

    def test_call_method_view_without_service_user(self) -> None:
        """Testing ReviewBotTaskResourceMixin.call_method_view without a
        configured Review Bot user
        """
        status_update = self._create_status_update()
        request = self._create_request(
            token=self._serialize_task_token(status_update),
        )

        extension = self.extension
        extension.settings['user'] = None
        extension.settings.save()

        self.spy_on(TaskSessionToken.validate_request)

        result = self.resource.call_method_view(
            request=request,
            method='GET',
            view=_view,
        )

        self.assertIs(result, PERMISSION_DENIED)
        self.assertIsInstance(request.user, AnonymousUser)
        self.assertSpyNotCalled(WebAPIResource.call_method_view)
        self.assertSpyNotCalled(TaskSessionToken.validate_request)

    def test_call_method_view_without_extension(self) -> None:
        """Testing ReviewBotTaskResourceMixin.call_method_view without an
        enabled Review Bot extension
        """
        status_update = self._create_status_update()
        request = self._create_request(
            token=self._serialize_task_token(status_update),
        )

        self.spy_on(TaskSessionToken.validate_request)

        # Temporarily remove the extension instance just for the check,
        # simulating some half-broken state.
        with mock.patch.object(ReviewBotExtension, 'instance', None):
            result = self.resource.call_method_view(
                request=request,
                method='GET',
                view=_view,
            )

        self.assertIs(result, PERMISSION_DENIED)
        self.assertIsInstance(request.user, AnonymousUser)
        self.assertSpyNotCalled(WebAPIResource.call_method_view)
        self.assertSpyNotCalled(TaskSessionToken.validate_request)

    def _create_request(
        self,
        *,
        token: (str | None) = None,
        local_site: (LocalSite | None) = None,
    ) -> HttpRequest:
        """Return an HTTP request for calling the resource.

        If a token is provided, it will be included in the request's headers.

        Args:
            token (str, optional):
                The token to send, if any.

            local_site (reviewboard.site.models.LocalSite, optional):
                The Local Site for the request.

        Returns:
            django.http.HttpRequest:
            The request.
        """
        headers: dict[str, str] = {}

        if token is not None:
            headers[TOKEN_HEADER] = token

        return self.create_http_request(
            headers=headers,
            local_site=local_site,
        )

    def _create_status_update(
        self,
        *,
        local_site: (LocalSite | None) = None,
    ) -> StatusUpdate:
        """Return a new Status Update for a task.

        This will create both the review request and the Status Update
        for the test.

        Args:
            local_site (reviewboard.site.models.LocalSite, optional):
                The Local Site for the review request, if any.

        Returns:
            reviewboard.reviews.models.StatusUpdate:
            The Status Update.
        """
        return self.create_task_status_update(
            self.create_review_request(local_site=local_site),
            user=self.user,
        )

    def _serialize_task_token(
        self,
        status_update: StatusUpdate,
    ) -> str:
        """Return a serialized task token for a Status Update.

        Args:
            status_update (reviewboard.reviews.models.StatusUpdate):
                The Status Update for the task.

        Returns:
            str:
            The serialized token.
        """
        token = (
            TaskSessionToken(status_update=status_update)
            .serialize()
        )
        assert token is not None

        return token
