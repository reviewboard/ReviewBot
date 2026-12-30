"""Unit tests for reviewbotext.integration.

Version Added:
    5.0
"""

from __future__ import annotations

from reviewbotext.tests.testcase import TestCase


class ReviewBotIntegrationTests(TestCase):
    """Unit tests for ReviewBotIntegration."""

    fixtures = ['test_users']

    def test_get_matching_configs(self) -> None:
        """Testing ReviewBotIntegration._get_matching_configs"""
        review_request = self.create_review_request()

        tool = self.get_or_create_tool()
        config = self.create_integration_config(tool_id=tool.pk)

        self.assertEqual(
            list(self.integration._get_matching_configs(review_request)),
            [
                (
                    config,
                    tool,
                    {},
                    {
                        'comment_unmodified': False,
                        'max_comments': 30,
                        'notify_owner_only': False,
                        'open_issues': True,
                        'run_manually': False,
                    },
                ),
            ],
        )

    def test_get_matching_configs_with_missing_tool(self) -> None:
        """Testing ReviewBotIntegration._get_matching_configs with a config
        specifying a tool that does not exist
        """
        review_request = self.create_review_request()

        tool = self.get_or_create_tool()
        config = self.create_integration_config(tool_id=tool.pk)
        self.create_integration_config(tool_id=tool.pk + 1000)

        with self.assertLogs() as logs:
            configs = list(self.integration._get_matching_configs(
                review_request,
            ))

        self.assertEqual(
            configs,
            [
                (
                    config,
                    tool,
                    {},
                    {
                        'comment_unmodified': False,
                        'max_comments': 30,
                        'notify_owner_only': False,
                        'open_issues': True,
                        'run_manually': False,
                    },
                ),
            ],
        )

        self.assertEqual(
            logs.output,
            [
                'ERROR:reviewbotext.integration:Skipping Review Bot '
                'integration config Config for Review Bot tool 1001 (2) '
                'because Tool with pk=1001 does not exist.',
            ],
        )

    def test_get_matching_configs_without_tool_setting(self) -> None:
        """Testing ReviewBotIntegration._get_matching_configs with a config
        without a tool set
        """
        review_request = self.create_review_request()

        self.create_integration_config(tool_id=None)

        self.assertEqual(
            list(self.integration._get_matching_configs(review_request)),
            [],
        )
