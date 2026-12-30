"""Base support for Review Bot extension unit tests.

Version Added:
    3.0
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from reviewboard.extensions.testing import ExtensionTestCase
from reviewboard.integrations.base import get_integration_manager
from reviewboard.integrations.models import IntegrationConfig

from reviewbotext.extension import ReviewBotExtension
from reviewbotext.integration import ReviewBotIntegration
from reviewbotext.models import Tool
from reviewbotext.sessions import (
    EXECUTION_ID_KEY,
    TOKEN_HEADER,
    TOOL_ID_KEY,
    TaskSessionToken,
)

if TYPE_CHECKING:
    from typing import Any

    from django.contrib.auth.models import User
    from reviewboard.reviews.models import ReviewRequest, StatusUpdate


class TestCase(ExtensionTestCase):
    """Base class for Review Bot extension tests.

    Version Added:
        3.0
    """

    extension_class = ReviewBotExtension

    ######################
    # Instance variables #
    ######################

    #: The extension used for testing.
    extension: ReviewBotExtension

    #: The integration instance for Review Bot.
    #:
    #: Version Added:
    #:     5.0
    integration: ReviewBotIntegration

    def setUp(self) -> None:
        """Set up state for the test.

        This will make the integration available as :py:attr:`integration`.

        Version Added:
            5.0
        """
        super().setUp()

        integration_id = ReviewBotIntegration.integration_id
        assert integration_id is not None

        integration = get_integration_manager().get_integration(integration_id)
        assert isinstance(integration, ReviewBotIntegration)

        self.integration = integration

    def get_or_create_tool(self) -> Tool:
        """Return a Review Bot tool for testing.

        This will be created if it doesn't already exist.

        Version Added:
            5.0

        Returns:
            reviewbotext.models.Tool:
            The tool.
        """
        return Tool.objects.get_or_create(
            entry_point='test-tool',
            version='1.0',
            defaults={
                'description': 'A tool for testing.',
                'in_last_update': True,
                'name': 'Test Tool',
                'timeout': 100,
                'tool_options': '[]',
                'working_directory_required': False,
            },
        )[0]

    def create_review_bot_user(self) -> User:
        """Create a user and set it as the Review Bot user.

        Version Added:
            5.0

        Returns:
            django.contrib.auth.models.User:
            The new user.
        """
        user = self.create_user(username='reviewbot')
        self.extension.settings['user'] = user.pk

        return user

    def create_integration_config(
        self,
        *,
        tool_id: int | None,
    ) -> IntegrationConfig:
        """Create a Review Bot configuration for testing.

        The configuration will be used with the provided tool and will be
        set to match all repositories.

        Version Added:
            5.0

        Args:
            tool_id (int):
                The Tool ID to configure, or ``None`` to leave it unset.

        Returns:
            reviewboard.integrations.models.IntegrationConfig:
            The new configuration.
        """
        config = self.integration.create_config(
            name=f'Config for Review Bot tool {tool_id}',
            enabled=True,
            save=False,
        )
        assert isinstance(config, IntegrationConfig)

        # Set it to match every review request.
        config.settings['conditions'] = {
            'conditions': [],
            'mode': 'always',
        }

        if tool_id is not None:
            config.settings['tool'] = tool_id

        config.save()

        # Make sure the new configuration is seen on the next lookup.
        #
        # The standard cache clear should clear the new configuration after
        # the test has been run.
        get_integration_manager().clear_all_configs_cache()

        return config

    def create_task_status_update(
        self,
        review_request: ReviewRequest,
        *,
        user: User,
        execution_id: str = 'test-execution-id',
        tool: (Tool | None) = None,
    ) -> StatusUpdate:
        """Create a Status Update set up for a Review Bot task.

        Version Added:
            5.0

        Args:
            review_request (reviewboard.reviews.models.ReviewRequest):
                The review request the task is for.

            user (django.contrib.auth.models.User):
                The Review Bot user.

            execution_id (str, optional):
                The execution ID for the task.

            tool (reviewbotext.models.Tool, optional):
                The tool being run. One is created if not provided.

        Returns:
            reviewboard.reviews.models.StatusUpdate:
            The new Status Update.
        """
        if tool is None:
            tool = self.get_or_create_tool()

        status_update = self.create_status_update(
            review_request,
            user=user,
            service_id='reviewbot.1',
            summary=tool.name,
        )
        status_update.extra_data[EXECUTION_ID_KEY] = execution_id
        status_update.extra_data[TOOL_ID_KEY] = tool.pk
        status_update.save(update_fields=('extra_data',))

        return status_update

    def get_token_headers(
        self,
        token: str,
    ) -> dict[str, Any]:
        """Return client headers for authenticating with a task session token.

        Version Added:
            5.0

        Args:
            token (str):
                The task session token to send.

        Returns:
            dict:
            The headers to pass to the test client.
        """
        return {
            'headers': {
                TOKEN_HEADER: token,
            },
        }

    def get_task_session_token_headers(
        self,
        status_update: StatusUpdate,
    ) -> dict[str, Any]:
        """Return test client headers with a new task session token.

        Version Added:
            5.0

        Args:
            status_update (reviewboard.reviews.models.StatusUpdate):
                The Status Update for the task.

        Returns:
            dict:
            The headers to pass to the test client.
        """
        token_value = (
            TaskSessionToken(status_update=status_update)
            .serialize()
        )
        assert token_value is not None

        return self.get_token_headers(token_value)
