"""Short-lived tokens that let workers talk to the Review Bot API.

Version Added:
    5.0
"""

from __future__ import annotations

import json
import logging
import re
from datetime import timedelta
from typing import TYPE_CHECKING

from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from reviewboard.reviews.models import StatusUpdate

if TYPE_CHECKING:
    from typing import ClassVar, Final, Self

    from django.contrib.auth.models import User
    from django.http import HttpRequest
    from typelets.json import JSONDict
    from reviewboard.site.models import LocalSite


logger = logging.getLogger(__name__)


#: The HTTP header workers use to send a token.
#:
#: Version Added:
#:     5.0
TOKEN_HEADER = 'X-ReviewBot-Task-Token'


#: The StatusUpdate extra_data key containing the current execution ID.
#:
#: Version Added:
#:     5.0
EXECUTION_ID_KEY = '__execution-id'


#: The StatusUpdate extra_data key containing the ID of the tool being run.
#:
#: Version Added:
#:     5.0
TOOL_ID_KEY = '__tool-id'


class BaseToken:
    """Base class for Review Bot tokens.

    This provides the core functionality for building and validating
    tokens used for short-term requests between Review Bot workers and
    the Review Bot API.

    Subclasses must implement all the required class attributes and methods
    needed for validating and constructing tokens.

    Version Added:
        5.0
    """

    #: A regex matching the anchor part of a token value.
    #:
    #: This must be set by subclasses.
    anchor_re: ClassVar[re.Pattern]

    #: The default expiration for a token in seconds.
    #:
    #: This must be set by subclasses.
    default_expiration_secs: ClassVar[int]

    #: The setting for controlling default expiration for a token in seconds.
    #:
    #: This must be set by subclasses.
    default_expiration_setting: ClassVar[str]

    #: The salt identifier used for token hashes.
    #:
    #: This must be set by subclasses.
    salt: ClassVar[str]

    #: The maximum size of a token before it's rejected.
    _MAX_TOKEN_LEN: Final[int] = 256

    #: A regex for parsing a token value.
    _TOKEN_RE: Final[re.Pattern] = re.compile(
        r'^t=(?P<expiration>\d+);'
        r'(?P<anchor>[^;]+);'
        r'(?P<hash>[0-9a-f]{64})$'
    )

    ######################
    # Instance variables #
    ######################

    #: The expiration time for the token, as a UNIX timestamp.
    expiration_time: int

    #: The Review Bot service user associated with this token.
    user: User

    @classmethod
    def validate_request(
        cls,
        request: HttpRequest,
        *,
        user: (User | None) = None,
        **kwargs,
    ) -> Self | None:
        """Validate a token in a request, returning the token if successful.

        This will parse the token value found in an HTTP request and check
        if it's in the correct format, hasn't expired, matches any state
        required by the specific token format, and has a matching hash.

        If the token is valid, it will be returned.

        Args:
            request (django.http.HttpRequest):
                The HTTP request from the client.

            user (django.contrib.auth.models.User, optional):
                The Review Bot service user.

                This defaults to the configured user.

            **kwargs (dict, optional):
                Optional keyword arguments to pass to
                :py:meth:`build_for_validation`.

        Returns:
            BaseToken:
            The token instance, or ``None`` if not found in the request
            or validation failed.
        """
        if token_value := request.headers.get(TOKEN_HEADER):
            return cls.validate_token(
                token_value,
                user=user,
                **kwargs,
            )

        # No token was provided. It may just be bot traffic. Just outright
        # disallow this.
        return None

    @classmethod
    def validate_token(
        cls,
        token_value: str | None,
        *,
        user: (User | None) = None,
        **kwargs,
    ) -> Self | None:
        """Validate a token value, returning the token if successful.

        This will parse the provided token value and check if it's in the
        correct format, hasn't expired, matches any state required by the
        specific token format, and has a matching hash.

        If the token is valid, it will be returned.

        Note that we're not logging any specifics of the token, since even
        if the value is malformed it's still effectively credentials and
        should not be logged anywhere.

        Args:
            token_value (str):
                The token value to parse.

            user (django.contrib.auth.models.User, optional):
                The Review Bot service user, or ``None`` to use a default.

            **kwargs (dict, optional):
                Optional keyword arguments to pass to
                :py:meth:`build_for_validation`.

        Returns:
            BaseToken:
            The token instance, or ``None`` if validation failed.
        """
        if not isinstance(token_value, str):
            return None

        # Make sure the token doesn't exceed our generous cap.
        if len(token_value) > cls._MAX_TOKEN_LEN:
            return None

        m = cls._TOKEN_RE.match(token_value)

        if not m:
            return None

        # Check the token's expiration and anchor.
        expiration_time = int(m.group('expiration'))

        if expiration_time <= timezone.now().timestamp():
            logger.debug('Received expired Review Bot token')
            return None

        anchor_m = cls.anchor_re.match(m.group('anchor'))

        if not anchor_m:
            return None

        # The token hasn't expired. Let the subclass check the anchor.
        token = cls.build_for_validation(
            expiration_time=expiration_time,
            anchor_m=anchor_m,
            user=user,
            **kwargs,
        )

        if token is None:
            return None

        # We have a valid token. Compare hashes.
        expected_hash = token.build_token_hash()

        if (expected_hash is None or
            not constant_time_compare(m.group('hash'), expected_hash)):
            # The token hash was not a match. This may be a stale token or
            # it may be hand-crafted. Either way, don't clutter up logs.
            # Just invalidate it.
            return None

        # It's valid. Return the validated token.
        return token

    @classmethod
    def build_for_validation(
        cls,
        *,
        expiration_time: int,
        anchor_m: re.Match,
        user: User | None,
        **kwargs,
    ) -> Self | None:
        """Return a token to check for validation.

        This is responsible for checking the provided arguments and, if
        valid, returning a new token instance.

        By default, this returns a new token with the given user and
        expiration. Subclasses can override this to perform additional
        checks based on the anchor.

        The resulting token will be compared against a provided token and,
        if it's a match, the token will be made available to the caller.

        Args:
            expiration_time (int):
                The expiration time for the token, as a UNIX timestamp.

            anchor_m (re.Pattern):
                A valid regex match for the anchor.

            user (django.contrib.auth.models.User):
                The Review Bot service user, or ``None`` to use a default.

            **kwargs (dict):
                Additional keyword arguments passed during validation.

        Returns:
            BaseToken:
            The token instance.
        """
        return cls(
            expiration_time=expiration_time,
            user=user,
        )

    def __init__(
        self,
        *,
        expiration_time: (int | None) = None,
        user: (User | None) = None,
    ) -> None:
        """Initialize the token.

        Args:
            expiration_time (int, optional):
                The expiration time for the token, as a UNIX timestamp.

                If not provided, one will be computed based on the default
                expiration time.

            user (django.contrib.auth.models.User, optional):
                The Review Bot service user.

                This defaults to the configured user.
        """
        if expiration_time is None or user is None:
            from reviewbotext.extension import ReviewBotExtension

            extension = ReviewBotExtension.instance
            assert isinstance(extension, ReviewBotExtension)

            if expiration_time is None:
                expiration_secs = (
                    extension.settings.get(self.default_expiration_setting) or
                    self.default_expiration_secs
                )

                expiration_time = int(
                    (timezone.now() + timedelta(seconds=expiration_secs))
                    .timestamp()
                )

            if user is None:
                user = extension.user
                assert user is not None

        self.expiration_time = expiration_time
        self.user = user

    def serialize(self) -> str | None:
        """Serialize the token.

        This will produce a token that can be sent over the queue.

        Returns:
            str:
            The serialized token string.
        """
        token_hash = self.build_token_hash()

        if token_hash is None:
            return None

        anchor = self.get_token_anchor()

        return f't={self.expiration_time};{anchor};{token_hash}'

    def build_token_hash(self) -> str | None:
        """Return a new SHA256 token hash for the token.

        This will return the hash that would be included in the serialized
        token value. It may also return ``None`` if state needed to calculate
        the hash is missing.

        Returns:
            str:
            The SHA256 token hash, or ``None`` if any required values are
            missing.
        """
        result = self.build_token_payload()

        if result is None:
            return None

        return salted_hmac(
            self.salt,
            json.dumps(
                result,
                sort_keys=True,
            ),
            algorithm='sha256',
        ).hexdigest()

    def build_token_payload(self) -> JSONDict | None:
        """Return a payload used to calculate the token hash.

        Subclasses should always include the parent method's results, and
        are free to modify it with any additional payload state. They may also
        return ``None`` if any required state is missing in order to avoid
        serializing the token.

        Returns:
            dict:
            The resulting token data.
        """
        return {
            'expiration': self.expiration_time,
            'user_id': self.user.pk,
        }

    def get_token_anchor(self) -> str:
        """Return the anchor value to include in the serialized token value.

        An anchor is a value that helps identify this token's key state for
        validation and separates it from other token types.

        Returns:
            str:
            The anchor value for the token.
        """
        raise NotImplementedError


class TaskSessionToken(BaseToken):
    """Tokens used for workers running a task.

    The token is tied to the StatusUpdate and to the execution ID and tool
    stored in its ``extra_data``. If those change, the token will be
    invalidated.

    Version Added:
        5.0
    """

    anchor_re = re.compile(r'^s=(?P<status_update_id>\d+)$')

    default_expiration_secs = 60 * 60 * 24
    default_expiration_setting = 'task_session_token_expiration_secs'
    salt = 'reviewbotext.sessions.task'

    ######################
    # Instance variables #
    ######################

    #: The Status Update that the token is bound to.
    status_update: StatusUpdate

    @classmethod
    def build_for_validation(
        cls,
        *,
        expiration_time: int,
        anchor_m: re.Match,
        user: User | None,
        local_site: (LocalSite | None) = None,
        **kwargs,
    ) -> Self | None:
        """Return a token to check for validation.

        This is responsible for checking the provided arguments and, if
        valid, returning a new token instance.

        It will attempt to look up the Status Update referenced by the
        token. If found, a new token instance will be returned.

        Args:
            expiration_time (int):
                The expiration time for the token, as a UNIX timestamp.

            anchor_m (re.Pattern):
                A valid regex match for the anchor.

            user (django.contrib.auth.models.User):
                The Review Bot service user, or ``None`` to use a default.

            local_site (reviewboard.site.models.LocalSite, optional):
                A Local Site to include when validating the Status Update.

            **kwargs (dict, unused):
                Unused keyword arguments passed during validation.
        """
        try:
            # Note that we're select-relating the review request so that
            # it's cheap to get the resulting review request in the API
            # handlers.
            status_update = (
                StatusUpdate.objects
                .select_related('review_request')
                .get(pk=int(anchor_m.group('status_update_id')),
                     review_request__local_site=local_site)
            )
        except (OverflowError, StatusUpdate.DoesNotExist):
            return None

        return cls(
            expiration_time=expiration_time,
            status_update=status_update,
            user=user,
        )

    def __init__(
        self,
        *,
        status_update: StatusUpdate,
        **kwargs,
    ) -> None:
        """Initialize the token.

        Args:
            status_update (reviewboard.reviews.models.StatusUpdate):
                The Status Update for the task.

            **kwargs (dict):
                Additional settings for the token.
        """
        super().__init__(**kwargs)

        self.status_update = status_update

    def get_token_anchor(self) -> str:
        """Return the anchor value to include in the serialized token value.

        An anchor is a value that helps identify this token's key state for
        validation and separates it from other token types.

        This anchor includes the Status Update that the token is tied to.

        Returns:
            str:
            The anchor value for the token.
        """
        return f's={self.status_update.pk}'

    def build_token_payload(self) -> JSONDict | None:
        """Return a payload used to calculate the token hash.

        This will extract the Review Bot tool ID and execution ID from
        the token's Status Update and, if found, build a hash around those,
        the Local Site, review request, and Status Update.

        Returns:
            dict:
            The resulting token data, or ``None`` if state is missing.
        """
        status_update = self.status_update
        extra_data = status_update.extra_data or {}
        execution_id = extra_data.get(EXECUTION_ID_KEY)
        tool_id = extra_data.get(TOOL_ID_KEY)

        if not execution_id or tool_id is None:
            return None

        review_request = status_update.review_request

        payload = super().build_token_payload()
        assert payload is not None

        payload.update({
            'execution_id': execution_id,
            'local_site_id': review_request.local_site_id,
            'review_request_id': review_request.pk,
            'status_update_id': status_update.pk,
            'tool_id': tool_id,
        })

        return payload


class ToolsRefreshToken(BaseToken):
    """Tokens used for refreshing tools for a worker.

    These tokens are valid for only 5 minutes by default, and are used to
    communicate a worker's tool information to the Review Bot extension.

    Version Added:
        5.0
    """

    anchor_re = re.compile(r'^p=refresh-tools$')
    default_expiration_secs = 60 * 5
    default_expiration_setting = 'tools_refresh_token_expiration_secs'
    salt = 'reviewbotext.sessions.refresh-tools'

    def get_token_anchor(self) -> str:
        """Return the anchor value to include in the serialized token value.

        An anchor is a value that helps identify this token's key state for
        validation and separates it from other token types.

        This anchor identifies the token as being for the purpose of
        refreshing tools.

        Returns:
            str:
            The anchor value for the token.
        """
        return 'p=refresh-tools'
