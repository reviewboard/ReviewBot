"""Unit tests for reviewbotext.sessions.ToolsRefreshToken.

Version Added:
    5.0
"""

from __future__ import annotations

import logging
from datetime import (
    datetime,
    timedelta,
    timezone as tz,
)
from typing import TYPE_CHECKING

import kgb
from django.test.client import RequestFactory
from django.utils import timezone

from reviewbotext.sessions import TOKEN_HEADER, ToolsRefreshToken
from reviewbotext.tests.testcase import TestCase

if TYPE_CHECKING:
    from django.contrib.auth.models import User


class ToolsRefreshTokenTests(kgb.SpyAgency, TestCase):
    """Unit tests for ToolsRefreshToken.

    Version Added:
        5.0
    """

    fixtures = ['test_users']

    ######################
    # Instance variables #
    ######################

    #: The Review Bot user used for the test.
    user: User

    def setUp(self) -> None:
        """Set up state for the test.

        This will create a Review Bot user for testing.
        """
        super().setUp()

        self.spy_on(
            timezone.now,
            op=kgb.SpyOpReturn(datetime(2026, 11, 25, 10, 20, 30,
                                        tzinfo=tz.utc)),
        )

        self.user = self.create_review_bot_user()

    def test_init(self) -> None:
        """Testing ToolsRefreshToken.__init__"""
        token = ToolsRefreshToken()

        self.assertGreater(token.expiration_time,
                           timezone.now().timestamp())
        self.assertEqual(token.user, self.extension.user)

    def test_init_with_expiration_time(self) -> None:
        """Testing ToolsRefreshToken.__init__ with expiration_time="""
        token = ToolsRefreshToken(expiration_time=123)

        self.assertEqual(token.expiration_time, 123)

    def test_init_with_user(self) -> None:
        """Testing ToolsRefreshToken.__init__ with user="""
        user = self.create_user(username='test123')
        token = ToolsRefreshToken(user=user)

        self.assertIs(token.user, user)

    def test_serialize(self) -> None:
        """Testing ToolsRefreshToken.serialize"""
        token = ToolsRefreshToken(expiration_time=123)

        self.assertEqual(
            token.serialize(),
            't=123;p=refresh-tools;465688ee4ff481f3ebe5bef0307fa4debff57c'
            'c766a6fc342f95ccfb1ba7c495'
        )

    def test_validate_request_with_empty_header(self) -> None:
        """Testing ToolsRefreshToken.validate_request with an empty token
        header
        """
        request = RequestFactory().get('/', headers={
            TOKEN_HEADER: '',
        })

        self.assertIsNone(ToolsRefreshToken.validate_request(request))

    def test_validate_request_without_header(self) -> None:
        """Testing ToolsRefreshToken.validate_request without a token header
        """
        request = RequestFactory().get('/')

        with self.assertNoLogs(level=logging.DEBUG):
            token = ToolsRefreshToken.validate_request(request)

        self.assertIsNone(token)

    def test_validate_token(self) -> None:
        """Testing ToolsRefreshToken.validate_token with valid token"""
        expiration = int((timezone.now() + timedelta(days=5)).timestamp())

        # Generate a valid token that we can compare against.
        orig_token = ToolsRefreshToken(expiration_time=expiration)
        token_value = orig_token.serialize()

        # Validate that token and see if it's a match.
        token = ToolsRefreshToken.validate_token(token_value)

        assert token is not None
        self.assertEqual(token.expiration_time, expiration)

    def test_validate_token_with_bad_type(self) -> None:
        """Testing ToolsRefreshToken.validate_token with bad type"""
        token = ToolsRefreshToken.validate_token(123)  # type: ignore

        self.assertIsNone(token)

    def test_validate_token_with_empty_token(self) -> None:
        """Testing ToolsRefreshToken.validate_token with empty token"""
        self.assertIsNone(ToolsRefreshToken.validate_token(''))

    def test_validate_token_with_malformed_token(self) -> None:
        """Testing ToolsRefreshToken.validate_token with malformed token"""
        token_value = (
            't=123p=refresh-tools;62c20057f081551aeac902ad9a0a6607b24'
            'b5b38c0f86884cb07adf2ab143ae8'
        )

        self.assertIsNone(ToolsRefreshToken.validate_token(token_value))

    def test_validate_token_with_expired_token(self) -> None:
        """Testing ToolsRefreshToken.validate_token with an expired token"""
        token_value = (
            't=123;p=refresh-tools;62c20057f081551aeac902ad9a0a6607b24'
            'b5b38c0f86884cb07adf2ab143ae8'
        )

        with self.assertLogs(level=logging.DEBUG) as logs:
            token = ToolsRefreshToken.validate_token(token_value)

        self.assertIsNone(token)
        self.assertEqual(
            logs.output,
            [
                'DEBUG:reviewbotext.sessions:Received expired Review Bot '
                'token',
            ],
        )

    def test_validate_token_with_bad_anchor(self) -> None:
        """Testing ToolsRefreshToken.validate_token with bad anchor"""
        expiration = int((timezone.now() + timedelta(days=5)).timestamp())
        token_value = (
            f't={expiration};XXXbadXXX;62c20057f081551aeac902ad9a0a6607b24'
            f'b5b38c0f86884cb07adf2ab143ae8'
        )

        self.assertIsNone(ToolsRefreshToken.validate_token(token_value))

    def test_validate_token_with_mismatching_hash(self) -> None:
        """Testing ToolsRefreshToken.validate_token with mismatched hash"""
        # Generate a valid token that we can compare against.
        orig_token = ToolsRefreshToken()

        token_value = orig_token.serialize()
        assert token_value is not None

        if token_value.endswith('0'):
            token_value = f'{token_value[:-1]}1'
        else:
            token_value = f'{token_value[:-1]}0'

        token = ToolsRefreshToken.validate_token(token_value)

        self.assertIsNone(token)

    def test_validate_token_with_max_length(self) -> None:
        """Testing ToolsRefreshToken.validate_token with a token at the
        maximum length
        """
        max_len = ToolsRefreshToken._MAX_TOKEN_LEN

        # Build a token with a 1-digit expiration to see how much room is
        # left, and then fill that room with expiration digits.
        base_token_value = (
            ToolsRefreshToken(expiration_time=9)
            .serialize()
        )
        assert base_token_value is not None

        expiration = int('9' * (max_len - len(base_token_value) + 1))
        token_value = (
            ToolsRefreshToken(expiration_time=expiration)
            .serialize()
        )

        assert token_value is not None
        self.assertEqual(len(token_value), max_len)

        # The token should validate.
        token = ToolsRefreshToken.validate_token(token_value)

        assert token is not None
        self.assertEqual(token.expiration_time, expiration)

    def test_validate_token_with_too_long_token(self) -> None:
        """Testing ToolsRefreshToken.validate_token with a token longer than
        the maximum length
        """
        max_len = ToolsRefreshToken._MAX_TOKEN_LEN

        # Build a token with a 1-digit expiration to see how much room is
        # left, and then fill that room with expiration digits plus one.
        base_token_value = (
            ToolsRefreshToken(expiration_time=9)
            .serialize()
        )
        assert base_token_value is not None

        expiration = int('9' * (max_len - len(base_token_value) + 2))
        token_value = (
            ToolsRefreshToken(expiration_time=expiration)
            .serialize()
        )

        assert token_value is not None
        self.assertEqual(len(token_value), max_len + 1)

        self.assertIsNone(ToolsRefreshToken.validate_token(token_value))
