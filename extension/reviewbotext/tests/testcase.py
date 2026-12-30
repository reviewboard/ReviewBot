"""Base support for Review Bot extension unit tests.

Version Added:
    3.0
"""

from __future__ import annotations

from reviewboard.extensions.testing import ExtensionTestCase
from reviewboard.integrations.base import get_integration_manager
from reviewboard.integrations.models import IntegrationConfig

from reviewbotext.extension import ReviewBotExtension
from reviewbotext.integration import ReviewBotIntegration
from reviewbotext.models import Tool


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
