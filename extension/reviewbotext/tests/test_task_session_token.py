"""Unit tests for reviewbotext.sessions.TaskSessionToken.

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
from reviewboard.reviews.models import StatusUpdate

from reviewbotext.sessions import TOKEN_HEADER, TaskSessionToken
from reviewbotext.tests.testcase import TestCase

if TYPE_CHECKING:
    from django.contrib.auth.models import User
    from reviewboard.reviews.models import ReviewRequest


class TaskSessionTokenTests(kgb.SpyAgency, TestCase):
    """Unit tests for TaskSessionToken.

    Version Added:
        5.0
    """

    fixtures = ['test_users']

    ######################
    # Instance variables #
    ######################

    #: The review request used for the test.
    review_request: ReviewRequest

    #: The Status Update used for the test.
    status_update: StatusUpdate

    #: The Review Bot user used for the test.
    user: User

    def setUp(self) -> None:
        """Set up state for the test.

        This will create a Review Bot user, review request, and Status Update
        that can be used for testing.
        """
        super().setUp()

        self.spy_on(
            timezone.now,
            op=kgb.SpyOpReturn(datetime(2026, 11, 25, 10, 20, 30,
                                        tzinfo=tz.utc)),
        )

        self.user = self.create_review_bot_user()
        self.review_request = self.create_review_request()
        self.status_update = self.create_task_status_update(
            self.review_request,
            user=self.user,
        )

    def test_init(self) -> None:
        """Testing TaskSessionToken.__init__"""
        status_update = self.status_update

        token = TaskSessionToken(status_update=status_update)

        self.assertGreater(token.expiration_time,
                           timezone.now().timestamp())
        self.assertIs(token.status_update, status_update)
        self.assertEqual(token.user, self.extension.user)

    def test_init_with_expiration_time(self) -> None:
        """Testing TaskSessionToken.__init__ with expiration_time="""
        token = TaskSessionToken(
            expiration_time=123,
            status_update=self.status_update,
        )

        self.assertEqual(token.expiration_time, 123)

    def test_init_with_user(self) -> None:
        """Testing TaskSessionToken.__init__ with user="""
        user = self.create_user(username='test123')
        token = TaskSessionToken(
            status_update=self.status_update,
            user=user,
        )

        self.assertIs(token.user, user)

    def test_serialize(self) -> None:
        """Testing TaskSessionToken.serialize"""
        status_update = self.status_update

        token = TaskSessionToken(
            expiration_time=123,
            status_update=status_update,
        )

        self.assertEqual(
            token.serialize(),
            f't=123;s={status_update.pk};628cc78731d132d05bcb22d48e1729'
            f'78cf1a0ee3ccc62915a3894c44092a333e'
        )

    def test_serialize_with_missing_execution_id(self) -> None:
        """Testing TaskSessionToken.serialize with missing __execution-id"""
        status_update = self.status_update
        del status_update.extra_data['__execution-id']

        token = TaskSessionToken(
            expiration_time=123,
            status_update=status_update,
        )

        self.assertIsNone(token.serialize())

    def test_serialize_with_missing_tool_id(self) -> None:
        """Testing TaskSessionToken.serialize with missing __tool-id"""
        status_update = self.status_update
        del status_update.extra_data['__tool-id']

        token = TaskSessionToken(
            expiration_time=123,
            status_update=status_update,
        )

        self.assertIsNone(token.serialize())

    def test_validate_request_with_empty_header(self) -> None:
        """Testing TaskSessionToken.validate_request with an empty token
        header
        """
        request = RequestFactory().get('/', headers={
            TOKEN_HEADER: '',
        })

        self.assertIsNone(TaskSessionToken.validate_request(request))

    def test_validate_request_without_header(self) -> None:
        """Testing TaskSessionToken.validate_request without a token header"""
        request = RequestFactory().get('/')

        self.assertIsNone(TaskSessionToken.validate_request(request))

    def test_validate_token(self) -> None:
        """Testing TaskSessionToken.validate_token with valid token"""
        status_update = self.status_update
        expiration = int((timezone.now() + timedelta(days=5)).timestamp())

        # Generate a valid token that we can compare against.
        orig_token = TaskSessionToken(
            expiration_time=expiration,
            status_update=status_update,
        )
        token_value = orig_token.serialize()

        # Validate that token and see if it's a match.
        token = TaskSessionToken.validate_token(token_value)

        assert token is not None
        self.assertEqual(token.expiration_time, expiration)
        self.assertEqual(token.status_update, status_update)

    def test_validate_token_with_bad_type(self) -> None:
        """Testing TaskSessionToken.validate_token with bad type"""
        token = TaskSessionToken.validate_token(123)  # type: ignore

        self.assertIsNone(token)

    def test_validate_token_with_empty_token(self) -> None:
        """Testing TaskSessionToken.validate_token with empty token"""
        self.assertIsNone(TaskSessionToken.validate_token(''))

    def test_validate_token_with_malformed_token(self) -> None:
        """Testing TaskSessionToken.validate_token with malformed token"""
        self.assertIsNone(TaskSessionToken.validate_token(
            't=123s=1;62c20057f081551aeac902ad9a0a6607b24'
            'b5b38c0f86884cb07adf2ab143ae8'
        ))

    def test_validate_token_with_expired_token(self) -> None:
        """Testing TaskSessionToken.validate_token with an expired token"""
        with self.assertLogs(level=logging.DEBUG) as logs:
            token = TaskSessionToken.validate_token(
                't=123;s=1;62c20057f081551aeac902ad9a0a6607b24'
                'b5b38c0f86884cb07adf2ab143ae8'
            )

        self.assertIsNone(token)
        self.assertEqual(
            logs.output,
            [
                'DEBUG:reviewbotext.sessions:Received expired Review Bot '
                'token',
            ],
        )

    def test_validate_token_with_bad_anchor(self) -> None:
        """Testing TaskSessionToken.validate_token with bad anchor"""
        expiration = int((timezone.now() + timedelta(days=5)).timestamp())

        self.assertIsNone(TaskSessionToken.validate_token(
            f't={expiration};XXXbadXXX;62c20057f081551aeac902ad9a0a6607b24'
            f'b5b38c0f86884cb07adf2ab143ae8'
        ))

    def test_validate_token_with_missing_anchor_state(self) -> None:
        """Testing TaskSessionToken.validate_token with missing
        anchor-referenced state
        """
        status_update = self.status_update

        # Generate a valid token that we can compare against.
        orig_token = TaskSessionToken(status_update=status_update)
        token_value = orig_token.serialize()

        # Delete the Status Update so that the token can't pull it from
        # the database when creating a new token for validation.
        status_update.delete()

        self.assertIsNone(TaskSessionToken.validate_token(token_value))

    def test_validate_token_with_invalidated_execution_id(self) -> None:
        """Testing TaskSessionToken.validate_token with invalidated
        execution ID
        """
        status_update = self.status_update

        # Generate a valid token that we can compare against.
        orig_token = TaskSessionToken(status_update=status_update)
        token_value = orig_token.serialize()

        # Change the execution ID.
        status_update.extra_data['__execution-id'] = 'new-id'
        status_update.save(update_fields=('extra_data',))

        token = TaskSessionToken.validate_token(token_value)

        self.assertIsNone(token)

    def test_validate_token_with_invalidated_tool_id(self) -> None:
        """Testing TaskSessionToken.validate_token with invalidated tool ID"""
        status_update = self.status_update

        # Generate a valid token that we can compare against.
        orig_token = TaskSessionToken(status_update=status_update)
        token_value = orig_token.serialize()

        # Change the tool ID.
        status_update.extra_data['__tool-id'] = 'new-id'
        status_update.save(update_fields=('extra_data',))

        token = TaskSessionToken.validate_token(token_value)

        self.assertIsNone(token)

    def test_validate_token_with_mismatching_hash(self) -> None:
        """Testing TaskSessionToken.validate_token with mismatched hash"""
        status_update = self.status_update

        # Generate a valid token that we can compare against.
        orig_token = TaskSessionToken(status_update=status_update)

        token_value = orig_token.serialize()
        assert token_value is not None

        if token_value.endswith('0'):
            token_value = f'{token_value[:-1]}1'
        else:
            token_value = f'{token_value[:-1]}0'

        self.assertIsNone(TaskSessionToken.validate_token(token_value))

    def test_validate_token_with_max_length(self) -> None:
        """Testing TaskSessionToken.validate_token with a token at the
        maximum length
        """
        status_update = self.status_update
        max_len = TaskSessionToken._MAX_TOKEN_LEN

        # Build a token with a 1-digit expiration to see how much room is
        # left, and then fill that room with expiration digits.
        base_token_value = (
            TaskSessionToken(
                expiration_time=9,
                status_update=status_update,
            )
            .serialize()
        )
        assert base_token_value is not None

        expiration = int('9' * (max_len - len(base_token_value) + 1))
        token_value = (
            TaskSessionToken(
                expiration_time=expiration,
                status_update=status_update,
            )
            .serialize()
        )

        assert token_value is not None
        self.assertEqual(len(token_value), max_len)

        # The token should validate.
        token = TaskSessionToken.validate_token(token_value)

        assert token is not None
        self.assertEqual(token.expiration_time, expiration)

    def test_validate_token_with_too_long_token(self) -> None:
        """Testing TaskSessionToken.validate_token with a token longer than
        the maximum length
        """
        status_update = self.status_update
        max_len = TaskSessionToken._MAX_TOKEN_LEN

        # Build a token with a 1-digit expiration to see how much room is
        # left, and then fill that room with expiration digits, plus one.
        base_token_value = (
            TaskSessionToken(
                expiration_time=9,
                status_update=status_update,
            )
            .serialize()
        )
        assert base_token_value is not None

        expiration = int('9' * (max_len - len(base_token_value) + 2))
        token_value = (
            TaskSessionToken(
                expiration_time=expiration,
                status_update=status_update,
            )
            .serialize()
        )

        assert token_value is not None
        self.assertEqual(len(token_value), max_len + 1)

        # This should not hit the StatusUpdate lookup.
        with self.assertNumQueries(0):
            self.assertIsNone(TaskSessionToken.validate_token(token_value))

    def test_validate_token_with_status_update_id_out_of_range(self) -> None:
        """Testing TaskSessionToken.validate_token with a Status Update ID
        out of range for the database
        """
        status_update = self.status_update
        status_update.pk = 2 ** 63

        token_value = (
            TaskSessionToken(status_update=status_update)
            .serialize()
        )

        # This should not hit the StatusUpdate lookup.
        with self.assertNumQueries(0):
            self.assertIsNone(TaskSessionToken.validate_token(token_value))
